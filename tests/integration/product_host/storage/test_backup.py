"""A workspace restored where nothing knows it has its prices, as they were known on each day, and
every Task it held, once."""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.project_layout import WORKSPACE_LOCK_NAME
from alphalattice.control.product_host.composition import agent_tables, entry
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceExperimentInput,
    read_research_workspace_manifest,
    update_research_workspace_manifest,
)
from alphalattice.control.product_host.maintenance.data_update import bind_existing_data_workspace
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    INPUT_NOT_IN_BACKUP,
    read_factor_bundle,
)
from alphalattice.control.product_host.storage import backup as backup_module
from alphalattice.control.product_host.storage.backup import (
    TASK_CONTROL_DATABASE,
    TASK_CONTROL_TABLES,
    BackupGeneration,
    WorkspaceBackupError,
    WorkspaceBackups,
)
from alphalattice.control.product_host.strategies import kept_tables
from alphalattice.control.task_control.registry import DuckDbTaskControlRegistry
from alphalattice.control.workspace_runtime.database import open_workspace_database
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer import carried_record, carried_tables, history, tables
from alphalattice.foundation.data_layer.history import own_root
from alphalattice.foundation.data_layer.history_file_tries import entry_of
from alphalattice.foundation.data_layer.log import read_committed_log, uuid7
from alphalattice.foundation.feature_engine.runtime import strategy_tables
from alphalattice.foundation.feature_engine.storage import carried_values
from alphalattice.foundation.market_data_ops.runtime.asked_names import AskedNames
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.storage import (
    corrections,
    listing_quality,
    market_snapshots,
    world,
    world_backup,
    world_companies,
    world_reads,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.filing_price_store import FilingPriceStore
from alphalattice.interface.local_application.cli_contract import (
    refusal_words,
    worded_refusal,
)
from alphalattice.kernel.config import BACKUP_ROOT_ENV, DATA_ROOT_ENV, Change, override
from tests.integration.data_layer.test_carried_record import begun
from tests.integration.market_data_ops.runtime.test_asked_names import (
    FIRST,
    FRIDAY,
    MONDAY,
    PROFILE,
    Source,
)
from tests.integration.market_data_ops.storage.test_world import DAYS, NEW, _written, bars
from tests.integration.product_host.strategies import test_kept_tables as strategies
from tests.integration.product_host.strategies.test_kept_tables import prices as prices
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import (
    _manifest,
    _resolved,
    _Resolver,
    admit_market_fixture,
)
from tests.researcher_methodology_surface.real_workspace import SYMBOLS
from tests.workspace_maintenance.local_data_provider import (
    NOW,
    recording_provider,
    unchanged_membership_source,
)
from tests.workspace_task_runner.task_control_support import task_contract

THURSDAY = FRIDAY - timedelta(days=1)
TEST_SOURCE = "src/alphalattice/control/product_host/storage/backup.py"
TABLES = (
    "raw_bar",
    "corporate_action",
    "session",
    "listing",
    "provider_symbol",
    "universe_member",
    "sector",
)
"""World's tables a workspace's prices stand in."""


@contextmanager
def _host(workspace: Path, root: Path, name: str = "w1") -> Iterator[Any]:
    """A Host's open of a workspace on a data root, up to where it answers."""
    with history.own_root(root):
        history.open_history(name, "Workspace", workspace, root=root)
        try:
            world_backup.admit(workspace, name)
            carried_record.admit(workspace)
            database = workspace / "market-data.duckdb"
            for store in (database, workspace / "asked-names.duckdb"):
                world.publish_pending(store, name)
            carried_tables.admit(workspace, name)
            world_companies.admit_companies(database, name, {})  # as a statement tells world first
            yield history.store()
        finally:
            history.release_history()


def _versions(port: Any) -> dict[str, list[tuple[Any, ...]]]:
    """Every version of each table by its id: when it was known and when it ceased to be."""
    return {
        table: port.lake.execute(
            f"SELECT v.version_id, v.known_asof, s.superseded_asof FROM lake.world.{table} v"
            f" LEFT JOIN lake.world.superseded s ON s.version_id = v.version_id"
            f" AND s.table_id = world_table_id('{table}') ORDER BY ALL"
        ).fetchall()
        for table in TABLES
    }


def _held(port: Any, moments: list[int]) -> list[tuple[Any, ...]]:
    """What a judgement reads: the rows world held at each moment, with the moments that saw
    them."""
    world_reads._log_tables(port.lake)
    return [
        tuple(row)
        for table in ("raw_bar", "corporate_action", "provider_symbol", "sector")
        for row in port.lake.execute(
            f"SELECT version_id, seen FROM {world_reads._seen(table, moments)} WHERE seen <> 0"
            " ORDER BY ALL"
        ).fetchall()
    ]


def _known(port: Any, at: datetime) -> list[tuple[Any, ...]]:
    """The closes a read finds as they were known at a moment."""
    rows = port.lake.execute(
        "SELECT listing_id, session_date, close, version_id FROM raw_bar_asof(?) ORDER BY ALL",
        [int(at.timestamp() * 1e6)],
    )
    return list(rows.fetchall())


class Kept(NamedTuple):
    """A workspace's prices on the computer they came to, and its backups: one of its first day,
    one after a day that brought a new session and corrected an old one, and the newest after two
    companies were asked about, whose prices are `asked`."""

    folder: Path
    backups: WorkspaceBackups
    first: BackupGeneration
    second: BackupGeneration
    versions: dict[str, list[tuple[Any, ...]]]
    known: list[list[tuple[Any, ...]]]
    told: dict[str, Any]
    frozen: list[tuple[Any, ...]]
    asked: dict[str, Any]
    moments: list[int]
    """Before anything was admitted, and after each of the three backups."""
    held: list[tuple[Any, ...]]


MOMENTS = tuple(NOW + timedelta(days=days) for days in (-5, 0, 3))
"""Before the last sessions, after the first day, and after the correction."""
ASKED = "SELECT * FROM price ORDER BY ALL"
NAMES = ("RKLB", "AAPL")
"""Two companies that are asked about, one of which the list holds too."""


def _asked(workspace: Path, source: Source) -> dict[str, Any]:
    """The prices of `NAMES`, asked of `source` on two days; a dividend between them has one of
    the histories read again whole."""
    asked = AskedNames(workspace, PROFILE)
    asked.fetch(NAMES, source, through=THURSDAY, observed_at=NOW, names={"RKLB": "Rocket Lab"})
    source.dividends["RKLB"] = (FRIDAY,)
    asked.fetch(NAMES, source, through=FRIDAY, observed_at=NOW + timedelta(hours=1))
    held = asked.held(NAMES)
    assert held["RKLB"].first == FIRST
    return held


def _named() -> list[list[Any]]:
    """Each company a question about prices finds, with its name."""
    found = history.read_sql(statement="SELECT DISTINCT symbol, name FROM company")
    assert found is not None
    return [list(row) for row in found["rows"]]


_UNMOVED = ("world/undated-session", "world/corporate_action", "world/provider_symbol")
"""What the second day changes nothing of."""


def _frozen(path: Path) -> list[tuple[Any, ...]]:
    """What a research input's own frozen selection reads."""
    with MarketDataRepository(path.parent)._connect(read_only=True) as connection:
        rows = connection.execute("SELECT * FROM raw_daily_bar_current ORDER BY ALL")
        return list(rows.fetchall())


@pytest.fixture(scope="module")
def kept(tmp_path_factory: pytest.TempPathFactory) -> Kept:
    """The workspace after its second day, closed; the cases restore from its backups."""
    folder = tmp_path_factory.mktemp("kept")
    store, manifest = _written(folder)
    workspace = folder / "workspace"
    backups = WorkspaceBackups(workspace, workspace_id="w1", root=folder / "backups")
    with _host(workspace, folder / "data") as port:
        first = backups.create(reason="REQUEST")
        moments = [0, port.log.clock()]
        (folder / "input").mkdir()
        with store.database.connect(read_only=False) as connection:
            market_snapshots.write_selection_index(
                connection,
                store.path,
                folder / "input" / "market-data.duckdb",
                scratch=folder,
                archive=world.universe_archive_tables(store.path, connection),
            )
        with store.writing():
            bars(store, manifest, (DAYS[1], NEW), 107.0, 2)
        second = backups.create(reason="DATA_UPDATE")
        moments.append(port.log.clock())
        asked = _asked(workspace, Source())
        backups.create(reason="REQUEST")
        moments.append(port.log.clock())
        told = history.read_sql(statement=ASKED)
        assert told is not None and told["rows"]
        known = [_known(port, at) for at in MOMENTS]
        assert len({str(rows) for rows in known}) == len(MOMENTS), "each moment knew another"
        frozen = _frozen(folder / "input" / "market-data.duckdb")
        held = _held(port, moments)
        assert len({seen for _, seen in held}) > 2, "the moments held different rows"
        return Kept(
            *(folder, backups, first, second, _versions(port), known, told, frozen, asked),
            *(moments, held),
        )


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_workspace_restored_on_another_computer_has_each_correction_with_its_number(
    tmp_path: Path,
) -> None:
    """They stand on the first computer's log alone, one of them made again after it was taken
    back; the other computer's log is told each as it stood, and what a decision holds is equal."""
    store, manifest = _written(tmp_path)
    backups = WorkspaceBackups(store.workspace, workspace_id="w1", root=tmp_path / "backups")

    def stands(market: MarketDataRepository) -> tuple[Any, ...]:
        told = [corrections.on_log("w1", table) for table in corrections.FACTS]
        with market._connect(read_only=True) as connection:
            own = [
                f"SELECT 1 FROM {market_snapshots.pending_table(market.path, table)}"
                for table in corrections.FACTS
            ]
            assert not connection.execute(" UNION ALL ".join(own)).fetchall()
        mark = market.execution_source_watermark(manifest, through=DAYS[-1])
        return *(rows.sort_by("revision_id").to_pylist() for rows in told), mark

    with _host(store.workspace, tmp_path / "data"):
        for offset, close in enumerate((107.0, 108.0, 107.0, 108.0), start=2):
            with store.writing():
                bars(store, manifest, DAYS[1:2], close, offset)
        was = stands(store)
        backups.create(reason="REQUEST")
    assert any(row[corrections.NUMBER] for row in was[0])
    restored = tmp_path / "restored"
    backups.restore(restored)
    with _host(restored, tmp_path / "another"):
        assert stands(MarketDataRepository(restored)) == was


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_workspace_restored_on_an_empty_root_has_its_prices_as_they_were_known(
    kept: Kept, tmp_path: Path
) -> None:
    """Each version has its id and times; a read at each of three moments, an input frozen before
    the backup and what was asked about beside the list, with its name, read the same; an input
    that stayed on the first computer is refused by name, with what to do."""
    restored = tmp_path / "restored"
    answer = kept.backups.restore(restored)
    assert answer["prices"] == backup_module.PRICES_HELD
    assert answer["asked_prices"] == backup_module.ASKED_HELD
    with _host(restored, tmp_path / "another") as port:
        here = _versions(port)
        for table in TABLES:
            assert here[table] == kept.versions[table], table
        assert [_known(port, at) for at in MOMENTS] == kept.known
        assert _held(port, kept.moments) == kept.held
        again = history.read_sql(statement=ASKED)
        assert again is not None and again["rows"] == kept.told["rows"]
        assert AskedNames(restored, PROFILE).held(NAMES) == kept.asked
        assert ["RKLB", "Rocket Lab"] in _named()
        shutil.copytree(kept.folder / "input", tmp_path / "input")
        assert _frozen(tmp_path / "input" / "market-data.duckdb") == kept.frozen
        with pytest.raises(DataError) as absent:  # an earlier study's own files are in no backup
            read_factor_bundle(restored, f"blake3:{'0' * 64}")
    refusal = worded_refusal(refused(absent.value.failure.code))
    assert refusal.items() >= refusal_words(INPUT_NOT_IN_BACKUP).items()
    assert not any((restored / folder).exists() for folder in world_backup.FOLDERS.values())


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_day_adds_its_own_objects_alone(kept: Kept) -> None:
    """The prices known before a backup are not kept again by the next one."""

    def rows(generation: BackupGeneration, table: str) -> dict[str | None, int | None]:
        path = f"world/{table}"
        return {one.month: one.rows for one in generation.entries if one.path == path}

    # Two companies: the new session stands in its own month, the old one's correction in the
    # month it was learned.
    assert rows(kept.first, "raw_bar") == {"2026-07": 2 * len(DAYS)}
    assert rows(kept.second, "raw_bar") == {"2026-07": 2 * len(DAYS) + 2, "2026-08": 2}
    assert rows(kept.second, "superseded") == {"2026-08": 2}
    held = {one.digest for one in kept.first.entries}
    same = [one for one in kept.second.entries if one.path in _UNMOVED]
    assert len(same) >= len(_UNMOVED) and all(one.digest in held for one in same)
    assert kept.second.prices is not None and kept.first.prices is not None
    assert kept.second.prices["snapshot"] > kept.first.prices["snapshot"]


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_restore_where_the_prices_are_adds_none_and_refuses_another_content(
    kept: Kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Restored twice on one computer, world has each version once; where one of them has another
    content, or the rows are of a newer form, the restore is refused and leaves no folder."""
    root = tmp_path / "another"
    for name in ("once", "twice"):
        with history.own_root(root):
            kept.backups.restore(tmp_path / name)
        with _host(tmp_path / name, root) as port:
            assert _versions(port) == kept.versions
            if name == "twice":
                port.lake.execute(
                    "UPDATE lake.world.raw_bar SET close = -1.0 WHERE version_id ="
                    " (SELECT min(version_id) FROM lake.world.raw_bar)"
                )
    entry = next(one for one in kept.first.entries if one.path == "world/definition")
    fields = {name: getattr(kept.first, name) for name in type(kept.first).model_fields}
    fields.pop("generation_hash")
    for named in ("../beside", "world/../../beside", "world/unknown", "market/unknown"):
        strange = (*kept.first.entries, entry.model_copy(update={"path": named}))
        with pytest.raises(ValueError, match="generation_invalid"):
            BackupGeneration.seal(**fields | {"entries": strange})
    refused = tmp_path / "refused"
    with history.own_root(root), pytest.raises(DataError) as conflict:
        kept.backups.restore(refused)
    assert conflict.value.failure.code == "data_layer.carried_version_conflict"
    monkeypatch.setattr(world_backup, "FORMAT", "alphalattice.world-rows.v0")
    with pytest.raises(DataError) as newer:
        kept.backups.restore(refused)
    assert newer.value.failure.code == "market_data_ops.backup_prices_newer"
    assert not refused.exists()


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_backup_with_a_file_where_the_stores_are_made_is_refused(
    kept: Kept, tmp_path: Path
) -> None:
    """However the platform lets the name be spelled, a restore opens no store a backup brought."""
    root = tmp_path / "backups"
    shutil.copytree(kept.backups.root, root)
    backups = WorkspaceBackups(kept.backups.workspace, workspace_id="w1", root=root)
    entry = next(one for one in kept.first.entries if one.path == "world/definition")
    fields = {name: getattr(kept.first, name) for name in type(kept.first).model_fields}
    fields.pop("generation_hash")
    named = [
        "market-data.duckdb",
        "market-data.duckdb.wal",
        backup_module.TASK_CONTROL_DATABASE.as_posix(),
        "held-state/market/market_profile.parquet",
    ]
    if sys.platform == "win32":  # elsewhere these name other files
        named += ["Market-Data.DuckDB", "market-data.duckdb::$DATA"]
    for place, name in enumerate(named):
        file = entry.model_copy(update={"kind": "FILE", "path": name, "rows": None})
        made = BackupGeneration.seal(**fields | {"entries": (*kept.first.entries, file)})
        short = made.generation_hash.rpartition(":")[2][:16]
        (root / "generations" / f"made-{short}.json").write_text(
            made.model_dump_json(), encoding="utf-8"
        )
        target = tmp_path / f"restored-{place}"
        with (
            history.own_root(tmp_path / "data"),
            pytest.raises(WorkspaceBackupError, match=r"^workspace_backup\.generation_invalid$"),
        ):
            backups.restore(target, generation_hash=made.generation_hash)
        assert not target.exists(), name


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_stop_in_the_middle_is_finished_by_the_next(
    kept: Kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first start cut off after some of the prices leaves the rest to the next one, and a
    backup cut off leaves no generation."""
    restored, root = tmp_path / "restored", tmp_path / "another"
    kept.backups.restore(restored)

    def cut(*_: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as stopped:  # after the prices, before the workspace's own list
        stopped.setattr(world_backup, "admit_universe_manifest", cut)
        with pytest.raises(KeyboardInterrupt), _host(restored, root):
            pass
    assert (restored / world_backup.FOLDER).is_dir()
    with _host(restored, root) as port:
        assert _versions(port) == kept.versions
        backups = WorkspaceBackups(restored, workspace_id="w1", root=tmp_path / "backups")
        asked: list[int] = []

        def stop() -> bool:
            asked.append(1)
            return any(backups.objects.root.rglob("*.parquet")) or len(asked) == 60

        with pytest.raises(backup_module._Stopped):
            backups.create(reason="REQUEST", stop=stop)
        assert not backups.generations()
        again = backups.create(reason="REQUEST")
    names = {(one.path, one.month) for one in kept.second.entries if one.path.startswith("world/")}
    assert names <= {(one.path, one.month) for one in again.entries}


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_backup_holds_its_own_workspace_and_what_an_update_has_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of two workspaces on one computer each backup has its own companies, and one made while an
    update writes has what the update wrote, which the restored workspace's first start reads. The
    room it is said to take counts its prices, which lie in no folder of it, and not the other's."""
    store, manifest = _written(tmp_path)
    workspace, root = tmp_path / "workspace", tmp_path / "data"
    other = MarketDataRepository(tmp_path / "other")
    one = replace(manifest.listings[0], listing_id="listing-ko", symbol="KO", provider_symbol="KO")
    theirs = replace(manifest, manifest_id="other", listings=(one,), revision_sha256="2" * 64)
    other.bootstrap(theirs)
    bars(other, theirs, DAYS, 103.0, 0, ("KO",))
    with _host(tmp_path / "other", root, "w2"):
        pass
    backups = WorkspaceBackups(workspace, workspace_id="w1", root=tmp_path / "backups")
    with _host(workspace, root) as port:
        both = _versions(port)
        with store.writing():
            bars(store, manifest, (NEW,), 107.0, 2)
            made = backups.create(reason="DATA_UPDATE")
        with closing(open_workspace_database(store.path, read_only=True)) as reader:
            assert backups.bytes_at_most(port.log) >= sum(one.size for one in made.entries)
            monkeypatch.setattr(world_backup, "PART_AT_MOST", 0)  # its rows alone
            counted = world_backup.bytes_at_most(reader, "w1") // world_backup.ROW_AT_MOST
        every = sum(map(len, _versions(port).values()))
    of_world = {f"world/{mark}{one}" for one in TABLES for mark in ("", world_backup.UNDATED)}
    assert sum(one.rows or 0 for one in made.entries if one.path in of_world) <= counted < every
    backups.restore(tmp_path / "restored")
    with _host(tmp_path / "restored", tmp_path / "another") as port:
        here = _versions(port)
        days = {(str(day), close) for _, day, close, _ in _known(port, MOMENTS[-1])}
    assert len(both["raw_bar"]) == 3 * len(DAYS) and len(here["raw_bar"]) == 2 * len(DAYS) + 2
    assert (str(NEW), 107.0) in days and not any(close == 103.0 for _, close in days)


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_backups_room_counts_every_judgement_of_a_workspace_with_few_prices(
    tmp_path: Path,
) -> None:
    """The judgements are written whole, of companies the workspace has no price of too, so they
    are counted whole, with the reason each gives. A few prices are as many files as their months,
    which take more than their rows do."""
    store, _ = _written(tmp_path)
    workspace = tmp_path / "workspace"
    backups = WorkspaceBackups(workspace, workspace_id="w1", root=tmp_path / "backups")

    def counted() -> int:
        with closing(open_workspace_database(store.path, read_only=True)) as reader:
            return world_backup.bytes_at_most(reader, "w1")

    with _host(workspace, tmp_path / "data"):
        few = counted()
        alone = backups.create(reason="REQUEST")
        assert few >= sum(one.size for one in alone.entries if one.path.startswith("world/"))
        reasons = [os.urandom(300).hex() for _ in range(2_000)]
        at = MOMENTS[-1]
        listing_quality.record(
            "w1",
            [
                listing_quality.Judged(f"l-{n}", listing_quality.UNREADY, why, at)
                for n, why in enumerate(reasons)
            ],
        )
        made = backups.create(reason="REQUEST")
        judged = sum(one.size for one in made.entries if "listing_quality" in one.path)
        assert judged >= 2_000 * 300 and counted() - few >= judged
        assert counted() >= sum(one.size for one in made.entries if one.path.startswith("world/"))


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_what_was_asked_about_is_in_the_backup_of_a_workspace_with_no_list(tmp_path: Path) -> None:
    """On a computer that never saw it a company's prices read as they were known, and only the
    days since are asked of the source."""
    workspace, source = tmp_path / "workspace", Source()
    backups = WorkspaceBackups(workspace, workspace_id="w1", root=tmp_path / "backups")
    with _host(workspace, tmp_path / "data") as port:
        asked = AskedNames(workspace, PROFILE)
        asked.fetch(["RKLB"], source, through=FRIDAY, observed_at=NOW)
        held, there = asked.held(["RKLB"]), _versions(port)
        backups.create(reason="REQUEST")
    restored = tmp_path / "restored"
    assert backups.restore(restored)["asked_prices"] == backup_module.ASKED_HELD
    assert not (restored / "market-data.duckdb").exists()
    source.asked.clear()
    with _host(restored, tmp_path / "another") as port:
        again = AskedNames(restored, PROFILE)
        assert _versions(port) == there and again.held(["RKLB"]) == held
        again.fetch(["RKLB"], source, through=MONDAY, observed_at=NOW + timedelta(days=2))
        assert {since for _, since in source.asked} == {FRIDAY + timedelta(days=1)}
        assert _versions(port)["raw_bar"] != there["raw_bar"]


Line = dict[str, tuple[int, int | None]]
"""A key's versions: the day each was known on, and the day it ceased to be, if it did; one that
never stood ended on day -1."""


FIRST_DAY = datetime(2030, 1, 1, tzinfo=UTC)
"""Day 0 of the lines below."""


def _admission(port: Any, day: int) -> str:
    """An admission another computer committed on this day, as the log is told of it."""
    name = f"theirs on day {day}"
    if not port.log.read("SELECT 1 FROM admission WHERE admission_id = ?", (name,)):
        known = int((FIRST_DAY + timedelta(days=day)).timestamp() * 1e6)
        attrs = {"provider_id": None, "dataset": "carried", "catalog_snapshot": None}
        attrs |= {"row_count": 0, "known_us": known, "parts": []}
        port.log.record("admission.committed", ("admission", name), attrs)
    return name


def _carry(port: Any, key: int, line: Line, again: dict[str, int]) -> int:
    """Carry one key's versions, each written again on the day `again` names."""
    at, versions = "TIMESTAMPTZ '2030-01-01 00:00:00Z' + INTERVAL {} DAY", []
    for version, (known, _) in line.items():
        versions.append(
            f"SELECT * REPLACE ('{_admission(port, known)}' AS admission_id,"
            f" CAST(md5('{key}{version}') AS UUID) AS"
            f" version_id, DATE '2031-01-01' + {key} AS session_date, {at.format(known)} AS"
            f" known_asof, {ord(version)}.0 AS close) FROM (FROM lake.world.raw_bar LIMIT 1)"
        )
    moments = [
        " UNION ALL ".join(
            [f"SELECT NULL::UUID AS version_id, NULL::TIMESTAMPTZ AS moment{by} WHERE false"]
            + [
                f"SELECT CAST(md5('{key}{version}') AS UUID), "
                + (at.format(day) if day >= 0 else "TIMESTAMPTZ '-infinity'")
                + (by and f", '{_admission(port, max(day, line[version][0]))}'")
                for version, day in of.items()
                if day is not None
            ]
        )
        for of, by in (
            ({name: ended for name, (_, ended) in line.items()}, ", NULL AS by_admission_id"),
            (again, ""),
        )
    ]
    return int(port.carry_known("raw_bar", " UNION ALL ".join(versions), *moments))


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_what_a_computer_knew_of_a_key_stands_from_its_first_moment(
    kept: Kept, tmp_path: Path
) -> None:
    """Every moment finds one version at most, and what the computer answered before stays; before
    it knew the key, the backup's versions stand as they were known."""
    cases: dict[str, tuple[Line, Line, str]] = {  # what stands here, the backup's, days 0 to 4
        "it knew the key later": ({"D": (3, None)}, {"A": (1, 2), "B": (2, None)}, "-ABDD"),
        "it knew the key earlier": ({"D": (1, None)}, {"A": (2, None)}, "-DDDD"),
        "one ancestor": ({"X": (1, 2), "D": (2, None)}, {"X": (1, 3), "B": (3, None)}, "-XDDD"),
        "a version before it": ({"D": (2, None)}, {"X": (1, None)}, "-XDDD"),
        "nothing of its own": ({"X": (1, None)}, {"X": (1, 3), "B": (3, None)}, "-XXBB"),
        "one that never stood owns no key": (
            {"X": (1, None), "R": (2, -1)},
            {"X": (1, 3), "B": (3, None)},
            "-XXBB",
        ),
        "held, never stood": ({"X": (1, -1)}, {"X": (1, 3), "B": (3, None)}, "-XXBB"),
        "held, never stood, before its own": (
            {"X": (1, -1), "D": (2, None)},
            {"X": (1, None)},
            "-XDDD",
        ),
        "held, never stood, after its own": (
            {"X": (2, -1), "D": (1, None)},
            {"X": (2, None)},
            "-DDDD",
        ),
        "never stood in either": (
            {"X": (1, None), "R": (2, -1)},
            {"X": (1, None), "R": (2, -1)},
            "-XXXX",
        ),
        "the root it was made on": (
            {"X": (1, 3), "B": (3, None)},
            {"X": (1, 3), "B": (3, None)},
            "-XXBB",
        ),
    }
    kept.backups.restore(tmp_path / "restored")
    with _host(tmp_path / "restored", tmp_path / "another") as port:
        for key, (name, (here, theirs, finds)) in enumerate(cases.items()):
            _carry(port, key, here, {})
            written = _carry(port, key, theirs, dict.fromkeys(theirs, 2))
            assert written == len(theirs.keys() - here.keys()), name
            found = [
                port.lake.execute(
                    "SELECT close FROM raw_bar_asof(epoch_us(TIMESTAMPTZ '2030-01-01 00:00:00Z'"
                    f" + INTERVAL {day} DAY)) WHERE session_date = DATE '2031-01-01' + {key}"
                ).fetchall()
                for day in range(5)
            ]
            assert found == [[] if one == "-" else [(float(ord(one)),)] for one in finds], name
            world_reads._log_tables(port.lake)
            days = [int((FIRST_DAY + timedelta(days=day)).timestamp() * 1e6) for day in range(5)]
            seen = port.lake.execute(
                f"SELECT seen, close FROM {world_reads._seen('raw_bar', days)}"
                f" WHERE session_date = DATE '2031-01-01' + {key} AND seen <> 0"
            ).fetchall()
            held = [[(close,) for at, close in seen if at >> day & 1] for day in range(5)]
            assert held == found, f"{name}: what it held then"
            assert _carry(port, key, theirs, dict.fromkeys(theirs, 2)) == 0, name
        again = port.lake.execute(
            "SELECT DISTINCT session_date - DATE '2031-01-01' FROM lake.world.raw_bar JOIN"
            " lake.world.rewritten USING (version_id) WHERE session_date > DATE '2030-12-31'"
            " ORDER BY 1"
        ).fetchall()
    assert again == [(0,), (4,), (5,), (6,), (9,), (10,)], (
        "nothing written again since the computer knew the key"
    )


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_workspace_no_backup_gave_back_is_prepared_as_before(
    qualified: Path, tmp_path: Path
) -> None:
    """A store with prices and no Panel, as a first use stopped on its way leaves it, is no
    restored one: its preparation is refused by name, and no second one is offered."""
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    backups = WorkspaceBackups(
        workspace, workspace_id=manifest.workspace_id, root=tmp_path / "backups"
    )
    backups.create(reason="REQUEST")
    stopped = tmp_path / "stopped"
    backups.restore(stopped)
    (stopped / "held-state" / "generation.json").unlink()
    with history.own_root(tmp_path / "another"), _served(stopped, recording_provider()) as service:
        asked: dict[str, Any] = {"method": "POST", "payload": {}}
        status, _, body = _request(service, "/api/workspace/preparation/plan", **asked)
    code = json.loads(body)["refused"]
    assert (status, code) == (400, "workspace_data_update.initialization_required")


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_a_restored_workspaces_update_fetches_only_the_days_since(
    qualified: Path, tmp_path: Path
) -> None:
    """On another computer an earlier study's input is refused by name, a new one is bound from
    the prices held, and the daily update asks its source for what it asks on the first one."""
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    backups = WorkspaceBackups(
        workspace, workspace_id=manifest.workspace_id, root=tmp_path / "backups"
    )
    there, here = recording_provider(), recording_provider()
    with _served(workspace, there) as service:
        backups.create(reason="REQUEST")
        _updated(service)
    restored = tmp_path / "elsewhere" / "restored"
    assert backups.restore(restored)["status"] == "RESTORED"
    # A workspace in use names the input its studies stand on, which stays on its first computer.
    left = ResearchWorkspaceExperimentInput(
        input_id="factor-development", binding_hash=f"blake3:{'0' * 64}"
    )
    update_research_workspace_manifest(
        restored,
        lambda now: now.with_bindings(experiment_inputs=(left,)),
        gate=WorkspaceMutationGate(),
    )
    with history.own_root(tmp_path / "another"), _served(restored, here) as service:
        ((listed,),) = [one["versions"] for one in _json(service, "/api/research-inputs")["inputs"]]
        words = refusal_words(INPUT_NOT_IN_BACKUP)
        assert listed["unreadable"] == INPUT_NOT_IN_BACKUP and listed["detail"] == words["detail"]
        chosen = f"research_input_id={left.input_id}&input_binding_hash={left.binding_hash}"
        _, _, body = _request(service, f"/api/experiments/controls?{chosen}")
        asked = json.loads(body)
        assert asked["failure_code"] == INPUT_NOT_IN_BACKUP and words.items() <= asked.items()
        _prepared(service)
        (anchor,) = read_research_workspace_manifest(restored).experiment_inputs or ()
        assert anchor.binding_hash != left.binding_hash, "bound anew, from the restored prices"
        assert not here.calls, "its Features come from the prices it was given"
        _updated(service)
    assert sorted(here.calls) == sorted(there.calls)


@pytest.mark.proves("product_host.a_restored_workspace_has_who_left_its_lists")
def test_a_company_that_left_a_list_comes_back_with_the_receipts_that_prove_it(
    tmp_path: Path,
) -> None:
    """Its price, dividend and settled receipt, as they were known, in no selection of the
    workspace."""
    _, manifest = _written(tmp_path)
    workspace, market = tmp_path / "workspace", manifest.profile
    backups = WorkspaceBackups(workspace, workspace_id="w1", root=tmp_path / "backups")
    bar = RawDailyBar("-", market.provider, DAYS[0], 9.0, 10.0, 8.0, 9.5, 1_000)
    paid = CorporateActionEvent("-", market.provider, DAYS[0], "CASH_DIVIDEND", None, 0.25)
    with _host(workspace, tmp_path / "data") as port:
        backups.create(reason="REQUEST")  # before anyone had left: it holds none, and says so
        filed = FilingPriceStore("w1", "S&P 100", market)
        filed.settle(
            *("US0000000001", (), [{"session": DAYS[0].isoformat()}], [bar], [paid]),
            proved=True,
            observed_at=NOW,
            version=1,
            read_through=DAYS[-1],
            still=lambda: None,
        )
        backups.create(reason="REQUEST")
        receipts, gone = filed.receipts(), world.world_listing(filed.listing("US0000000001"))
        versions = _versions(port)

    answer = backups.restore(tmp_path / "restored")

    assert answer["past_members"] == backup_module.MEMBERS_HELD
    assert answer["record"] == backup_module.RECORD_HELD
    with _host(tmp_path / "restored", tmp_path / "another") as port:
        assert FilingPriceStore("w1", "S&P 100", market).receipts() == receipts
        here = _versions(port)
        for table in ("raw_bar", "corporate_action", "listing", "provider_symbol"):
            assert here[table] == versions[table], table
        closes = "SELECT close FROM lake.world.raw_bar WHERE listing_id = ?"
        assert port.lake.execute(closes, (gone,)).fetchall() == [(9.5,)]
        again = MarketDataRepository(tmp_path / "restored")
        with again.database.connect(read_only=True) as connection:
            chosen = connection.execute(
                f"SELECT count(*) FROM {market_snapshots.VERSIONS} WHERE catalog_listing_id = ?",
                [gone],
            )
            assert chosen.fetchone() == (0,)
    assert not (tmp_path / "restored" / world_backup.MEMBERS).exists()
    first = min(backups.generations(), key=lambda one: one.created_at)
    assert first.members is None


@pytest.mark.proves("product_host.a_restored_workspace_has_its_prices")
def test_an_older_generation_says_its_prices_are_fetched_again(
    qualified: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A backup made before one held prices is restored as it was, says that it holds none, and
    the workspace's first preparation fetches them."""
    workspace = tmp_path / "workspace"
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    backups = WorkspaceBackups(
        workspace, workspace_id=manifest.workspace_id, root=tmp_path / "backups"
    )
    held = ("bar_revision", "workspace_maintenance_event", "universe_manifest")
    with monkeypatch.context() as older:
        older.setattr(world_backup, "read", lambda *_: None)
        older.setattr(backup_module, "MARKET_ROWS", held)
        older.setattr(carried_record, "read", lambda *_: None)
        older.setattr(carried_values, "read", lambda *_: iter(()))
        assert backups.create(reason="REQUEST").prices is None
    restored = tmp_path / "restored"
    answer = backups.restore(restored)
    assert answer["prices"] == backup_module.NO_PRICES_HELD
    assert answer["asked_prices"] == backup_module.NO_ASKED_HELD
    assert answer["past_members"] == backup_module.NO_MEMBERS_HELD
    assert answer["record"] == backup_module.NO_RECORD_HELD
    assert answer["factors"] == backup_module.NO_FACTORS_HELD
    source = recording_provider()
    with history.own_root(tmp_path / "another"), _served(restored, source) as service:
        _prepared(service)
    assert {symbols[0] for symbols, *_ in source.calls} >= set(SYMBOLS)
    from tests._support.storage_place_checks import assert_storage_places_known

    assert_storage_places_known(restored, tmp_path / "another")


def _prepared(service: Any) -> None:
    """The restored workspace's Features, worked out from its prices by its first preparation."""
    plan = _json(service, "/api/workspace/preparation/plan", method="POST", payload={})
    assert plan["status"] == "CONFIRMATION_REQUIRED", plan
    confirm = {"preparation_plan_hash": plan["plan_hash"]}
    ran = _json(service, "/api/workspace/preparation/confirm", method="POST", payload=confirm)
    assert ran["status"] == "ADMITTED", ran
    service.dispatcher.drain_for_tests()
    status = _json(service, f"/api/status?task_id={ran['task_id']}")
    assert status["lifecycle"] == "SUCCEEDED", {
        k: v for k, v in status.items() if "fail" in k or "detail" in k
    }


def _updated(service: Any) -> None:
    """The day's data update, run to its end."""
    planned = _json(service, "/api/data-update/plan", method="POST", payload={})
    assert planned["status"] == "PLANNED", planned
    run = {"update_plan_hash": planned["plan_hash"]}
    ran = _json(service, "/api/data-update/run", method="POST", payload=run)
    service.dispatcher.drain_for_tests()
    status = _json(service, f"/api/status?task_id={ran['task_id']}")
    assert status["lifecycle"] == "SUCCEEDED", {
        k: v for k, v in status.items() if "fail" in k or "detail" in k
    }
    inputs = _json(service, "/api/data-update")["inputs"]
    assert inputs["data_through"] == NOW.date().isoformat()


@contextmanager
def _served(workspace: Path, provider: Any) -> Iterator[Any]:
    """The workspace's Host, on this process's data root."""
    service = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=read_research_workspace_manifest(workspace),
        resolver=_Resolver(_resolved()),
        data_provider=provider,
        data_source_loader=unchanged_membership_source(SYMBOLS),
        clock=lambda: NOW,
    )
    service.start()
    try:
        service.operations.stop_file_scrub(None)
        yield service
    finally:
        service.stop()


AT = datetime(2026, 12, 1, tzinfo=UTC)
TASKS_COUNTED = {
    "tasks": "SELECT count(*) FROM workspace_task WHERE workspace_id = 'w'",
    "tries": "SELECT count(*) FROM trial",
    "tries of a task": "SELECT count(*) FROM trial WHERE task_id IS NOT NULL",
    "requests": "SELECT count(*) FROM event WHERE type = 'task.requested'",
}


class Made(NamedTuple):
    """A workspace with two Tasks and a try of the first, backed up before the second."""

    backups: WorkspaceBackups
    machine: Path
    earlier: str
    later: str


@contextmanager
def _open(workspace: Path, machine: Path) -> Iterator[DuckDbTaskControlRegistry]:
    """The workspace's Tasks as a Host's start opens it, on the data root `machine`."""
    with own_root(machine):
        history.open_history("w", "w", workspace, root=machine)
        try:
            session = WorkspaceApplicationSession.acquire(workspace)
            try:
                yield session.task_control_registry
            finally:
                session.close()
        finally:
            history.release_history()


def _counts(machine: Path) -> dict[str, int]:
    with read_committed_log(machine) as log:
        return {name: log.execute(sql).fetchone()[0] for name, sql in TASKS_COUNTED.items()}


@pytest.fixture
def made(tmp_path: Path) -> Made:
    workspace, machine = tmp_path / "workspace", tmp_path / "machine"
    workspace.mkdir()
    manifest = _manifest("w", data_root=str(machine)).model_dump_json(exclude_none=True)
    (workspace / "research-workspace.json").write_text(manifest, encoding="utf-8")
    backups = WorkspaceBackups(workspace, workspace_id="w", root=tmp_path / "backups" / "w")
    taken = []
    with _open(workspace, machine) as tasks:
        opened = history.opened_log()
        assert opened is not None
        log = opened[0]
        for name in ("first", "second"):
            envelope, goal, plan = task_contract(salt=name)
            task = tasks.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=AT)
            like = begun(log, name, "w")
            ((attrs,),) = log.read(
                "SELECT attrs FROM event WHERE type = 'trial.registered' AND subject_id = ?",
                (like,),
            )
            registered: dict[str, Any] = json.loads(attrs) | {"task_id": str(task.record.task_id)}
            log.record("trial.registered", ("trial", uuid7()), registered, workspace="w")
            log.flush()
            taken.append(backups.create(reason="REQUEST").generation_hash)
        tasks.request_cancel(  # after both backups, so the log has the Task further than they do
            task_id=task.record.task_id,
            expected_task_hash=task.record.record_hash,
            observed_at=AT + timedelta(minutes=1),
        )
    return Made(backups, machine, *taken)


def _restored(made: Made, target: Path, generation: str) -> Path:
    """The generation in a folder of its own, by the offline restore, which binds no data root."""
    with override(Change("offline-restore", {DATA_ROOT_ENV: None})):
        made.backups.restore(target, generation_hash=generation)
    return target


def _opened(workspace: Path, machine: Path) -> dict[str, int]:
    with _open(workspace, machine):
        pass
    return _counts(machine)


@pytest.mark.proves("product_host.a_restored_workspace_has_each_task_once")
@pytest.mark.parametrize("gone", ["nothing", "the-folder", "the-data-root"])
def test_a_restored_folder_has_each_task_once_wherever_it_opens(
    made: Made, tmp_path: Path, gone: str
) -> None:
    """Beside the original, once the original's folder has gone, and on another computer: the same
    Tasks and tries, those the log holds already left as it holds them."""
    was, before = _counts(made.machine), _lifecycles(made.machine)
    restored = _restored(made, tmp_path / "restored", made.later)
    machine = made.machine
    if gone == "the-folder":
        shutil.move(tmp_path / "workspace", tmp_path / "away")
    if gone == "the-data-root":
        shutil.move(machine, tmp_path / "away")
        machine = tmp_path / "another"
    assert _opened(restored, machine) == was
    if gone != "the-data-root":  # the log went on after the backup, and stands
        assert _lifecycles(machine) == before
    assert _opened(restored, machine) == was  # and a later start finds nothing left to move


@pytest.mark.proves("product_host.a_restored_workspace_has_each_task_once")
def test_an_older_generation_and_one_restored_twice_add_nothing_of_their_own(
    made: Made, tmp_path: Path
) -> None:
    """On the log that went on past them; alone, the older one is what it was."""
    was = _counts(made.machine)
    for name, generation in (("a", made.earlier), ("b", made.later), ("c", made.later)):
        assert _opened(_restored(made, tmp_path / name, generation), made.machine) == was, name
    alone = _opened(_restored(made, tmp_path / "d", made.earlier), tmp_path / "another")
    assert (alone["tasks"], alone["tries of a task"]) == (1, 1)
    assert _opened(_restored(made, tmp_path / "e", made.later), tmp_path / "another") == was


@pytest.mark.proves("product_host.a_restored_workspace_has_each_task_once")
def test_a_restore_stopped_half_way_is_begun_again_whole(
    made: Made, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    was = _counts(made.machine)
    with monkeypatch.context() as stopped:
        stopped.setattr(backup_module, "create_0_2_7_store", _killed)
        with pytest.raises(KeyboardInterrupt):
            _restored(made, tmp_path / "restored", made.later)
    restored = _restored(made, tmp_path / "restored", made.later)
    assert _opened(restored, tmp_path / "another") == was


@pytest.mark.proves("product_host.a_restored_workspace_has_each_task_once")
def test_a_folder_an_older_release_restored_without_its_tasks_is_refused_by_name(
    made: Made, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """At its start, before anything of it moves, where the log of its day is gone, with the
    command that restores its backup whole; beside that log it opens as it always has."""
    was = _counts(made.machine)
    folders = [_restored(made, tmp_path / name, made.later) for name in ("beside", "apart")]
    for folder in folders:  # as 0.3.1 wrote it, less each Task the log held on that day
        with open_workspace_database(folder / TASK_CONTROL_DATABASE, read_only=False) as store:
            for table in TASK_CONTROL_TABLES:
                store.execute(f"DELETE FROM {table}")
    assert _opened(folders[0], made.machine) == was
    (folders[1] / WORKSPACE_LOCK_NAME).touch()  # its start under that release had failed too
    kept = {path: path.stat().st_mtime_ns for path in folders[1].rglob("*") if path.is_file()}
    monkeypatch.setenv(BACKUP_ROOT_ENV, str(tmp_path / "backups"))
    with own_root(tmp_path / "another"):
        assert entry.serve(["--workspace", str(folders[1]), "--no-browser"]) == 2
        refused = json.loads(capsys.readouterr().out)
        assert refused["failure_code"] == "data_layer.restored_tasks_missing"
        assert "terminal_command" in refused["detail"]
        assert {path: path.stat().st_mtime_ns for path in kept} == kept
        command = refused["terminal_command"]
        with override(Change("offline-restore", {DATA_ROOT_ENV: None})):
            assert entry.run_line(command[command.index("--workspace") :]) == 0
    again = Path(command[command.index("--dir") + 1])
    assert again.parent == folders[1].parent
    assert _opened(again, tmp_path / "another") == was


def _killed(*_: object) -> None:
    raise KeyboardInterrupt


def _lifecycles(machine: Path) -> list[tuple[str, str]]:
    with read_committed_log(machine) as log:
        return log.execute("SELECT task_id, lifecycle FROM workspace_task ORDER BY 1").fetchall()


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """A Host on a workspace of no list, whose log a backup reads; `close` ends it."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(agent_tables, "free_floor_shortfall", lambda _root: 0)
    days = (strategies.DAYS[0], strategies.LAST)
    monkeypatch.setattr(kept_tables, "sessions_held", lambda _, **__: days)  # it has no prices
    with ExitStack() as stack:
        stack.enter_context(_host(workspace, tmp_path / "data"))
        yield SimpleNamespace(
            goals=SimpleNamespace(attributed_goal=lambda _sent: None),
            workspace_session=SimpleNamespace(workspace=workspace),
            close=stack.close,
        )


def _stood(log: Any, root: Path, trial: str) -> tuple[Any, ...]:
    """What a try's table is on a log: its rows, its steps, and whose hold it has."""
    (content,) = entry_of(log, trial).params["tables"].values()
    made = tables.found(log.read, root, "w1", "T", content=content)
    holds = "SELECT root_id FROM live_ref WHERE artifact_id = ? AND root_kind = 'pin'"
    tries = {str(one) for (one,) in log.read(holds, (made.artifact,))}
    body = None if made.body is None else made.body.read_bytes()
    pinned = tables.pinned(log.read, made.artifact)
    return body, made.steps, made.card, made.named_us, made.through, trial in tries, pinned


@pytest.mark.proves("product_host.a_table_strategy_goes_on_after_a_restore")
@pytest.mark.parametrize("beside", [False, True], ids=["another-computer", "beside-the-original"])
def test_a_strategy_made_from_a_table_is_judged_again_and_asked_its_next_day_after_a_restore(
    host: Any, prices: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, beside: bool
) -> None:
    """Two files on one table bring its rows once, each still its company's by the list known when
    they were made, and a table no strategy names stays out. A backup or a first open cut off at
    the tables is finished by the next."""
    monkeypatch.setattr(kept_tables, "bearers", strategy_tables.bearers)
    named = strategies.listed(str(strategies.DAYS[0]), one="KO", two="NVDA")
    strategies.registered(named)
    workspace = host.workspace_session.workspace
    backups = WorkspaceBackups(workspace, workspace_id="w1", root=tmp_path / "backups")
    strategies.kept(host)
    strategies.kept(host, "Other", source="SELECT 2")
    assert backups.create(reason="REQUEST").strategy_tables is None
    asked = {
        strategies.deployed(host, one): one
        for one in (strategies.file(), strategies.file(within=1))
    }
    kept_tables.keep_for_good(entry_of(strategies.opened()[0], next(iter(asked))).params["tables"])
    log, root, _ = strategies.opened()
    stood = {trial: _stood(log, root, trial) for trial in asked}
    with monkeypatch.context() as cut:
        cut.setattr(carried_tables, "body_name", _cut_off)
        with pytest.raises(KeyboardInterrupt):
            backups.create(reason="REQUEST")
    assert len(backups.generations()) == 1

    generation = backups.create(reason="REQUEST")
    told = backups.restore(tmp_path / "restored")["strategy_tables"]

    names = [one.path for one in generation.entries if one.path.startswith("strategy-tables/")]
    assert len(names) == 2 and "strategy-tables/tables.json" in names
    (rows,) = (
        one.size for one in generation.entries if one.path in names and "json" not in one.path
    )
    assert carried_tables.bytes_at_most(log, "another") == 0 < rows
    assert carried_tables.bytes_at_most(log, "w1") >= rows
    left = [{"name": "Other", "why": "NO_STRATEGY"}]
    assert (
        generation.strategy_tables
        == {"held": 1, "left_out": left}
        == {k: told[k] for k in ("held", "left_out")}
    )
    host.close()
    opened = tmp_path / "restored", tmp_path / ("data" if beside else "another")
    if not beside:
        with monkeypatch.context() as cut:
            cut.setattr(tables, "pin", _cut_off)
            with pytest.raises(KeyboardInterrupt), _host(*opened):
                pass
    with _host(*opened):
        log, root, _ = strategies.opened()
        assert {trial: _stood(log, root, trial) for trial in asked} == stood
        ((count,),) = log.read(
            "SELECT count(*) FROM event WHERE type = 'table.made' AND subject_id = 't'", ()
        )
        assert count == 1
        assert not (tmp_path / "restored" / carried_tables.FOLDER).exists()
        host.workspace_session.workspace = tmp_path / "restored"
        prices.days = strategies.DAYS
        if not beside:
            strategies.registered(named)  # as the Host's open does, long after the rows were made
        now, called = log.clock(), {"one": "KO", "two": "NVDA"}
        for trial, file in asked.items():
            contents = entry_of(log, trial).params["tables"]
            judge = kept_tables.of_a_try(tmp_path / "restored", file, contents)
            work = kept_tables.of_the_day(host, file, trial, strategies.LAST, now)
            for held, day in ((judge, strategies.DAYS[1]), (work, strategies.LAST)):
                assert (
                    held is not None and held.missed({day: ("one", "two")}, called)["T"].names == {}
                )


@pytest.mark.proves("product_host.a_table_strategy_goes_on_after_a_restore")
@pytest.mark.parametrize("why", ["LET_GO", "PAST_THE_BOUND", "DAMAGED"])
def test_a_table_whose_rows_a_backup_cannot_give_is_named_and_the_rest_comes(
    host: Any, prices: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    """Its steps come, so asking for it by name makes it again; until then its strategy waits."""
    workspace = host.workspace_session.workspace
    backups = WorkspaceBackups(workspace, workspace_id="w1", root=tmp_path / "backups")
    strategies.kept(host)
    lacks = strategies.deployed(host, strategies.file())
    prices.off = 1.0
    strategies.kept(host)
    stands = strategies.deployed(host, strategies.file())
    log, root, _ = strategies.opened()
    (content,) = entry_of(log, lacks).params["tables"].values()
    made = tables.found(log.read, root, "w1", "T", content=content)
    steps, size = made.steps, made.body.stat().st_size
    if why == "LET_GO":
        log.record("artifact.collected", ("artifact", made.artifact), workspace="w1")
        made.body.unlink()
    if why == "PAST_THE_BOUND":
        monkeypatch.setattr(carried_tables, "MOST_BYTES", 2 * size - 1)
    generation = backups.create(reason="REQUEST")
    if why == "DAMAGED":
        (body,) = [one for one in generation.entries if one.digest == _digest(log, made.artifact)]
        backups.objects.path(body.digest).write_bytes(b"other bytes")

    told = backups.restore(tmp_path / "restored")["strategy_tables"]

    assert (told["held"], told["left_out"]) == (1, [{"name": "T", "why": why}])
    host.close()
    with _host(tmp_path / "restored", tmp_path / "another"):
        log, root, _ = strategies.opened()
        body, came, *_ = _stood(log, root, lacks)
        assert body is None and came == steps
        contents = entry_of(log, lacks).params["tables"]
        with pytest.raises(DataError) as refused:
            kept_tables.of_a_try(tmp_path / "restored", strategies.file(), contents)
        assert refused.value.failure.code == "strategy.table_let_go"
        contents = entry_of(log, stands).params["tables"]
        assert kept_tables.of_a_try(tmp_path / "restored", strategies.file(), contents) is not None


def _cut_off(*_: Any, **__: Any) -> Any:
    raise KeyboardInterrupt


def _digest(log: Any, artifact: str) -> str:
    ((digest,),) = log.read(
        "SELECT content_digest FROM artifact WHERE artifact_id = ?", (artifact,)
    )
    return str(digest)
