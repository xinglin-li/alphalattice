"""An earlier release's tables of sectors, in the file of a test's workspace.

A workspace keeps what a source said of its companies' sectors on the machine it was served on. A
copy a test makes of one outlives that machine, as an earlier release's store does: what it has in
use is written back into the tables that release kept (`write_back`), beside its prices, and the
first Host that opens the copy brings them over by the product's own move (`bring`).
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.composition.research_workspace import named_workspace_id
from alphalattice.control.workspace_runtime.database import (
    open_workspace_database,
    table_columns,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.store_move import Moving
from alphalattice.foundation.market_data_ops.storage import (
    company_sectors,
    company_sectors_move,
    own_record_rows,
    own_records,
    sector_readings,
    world,
    world_reads,
)
from tests.pytest_environment import documents_on_log, replace_for_good

DDL = """
CREATE TABLE IF NOT EXISTS sector_classification_current (
  listing_id VARCHAR NOT NULL, provider VARCHAR NOT NULL, provider_symbol VARCHAR NOT NULL,
  sector_name VARCHAR NOT NULL, sector_key VARCHAR, payload_hash VARCHAR NOT NULL,
  evidence_hash VARCHAR NOT NULL, sector_revision VARCHAR NOT NULL,
  retrieved_at TIMESTAMP NOT NULL, PRIMARY KEY (listing_id, provider));
CREATE TABLE IF NOT EXISTS sector_classification_revision (
  revision_id VARCHAR PRIMARY KEY, listing_id VARCHAR NOT NULL, provider VARCHAR NOT NULL,
  prior_payload_hash VARCHAR, next_payload_hash VARCHAR NOT NULL,
  sector_revision VARCHAR NOT NULL, revision_kind VARCHAR NOT NULL,
  retrieved_at TIMESTAMP NOT NULL, prior_sector_name VARCHAR, sector_name VARCHAR,
  effective_session DATE);
CREATE TABLE IF NOT EXISTS sector_reference_receipt (
  receipt_hash VARCHAR PRIMARY KEY, manifest_revision VARCHAR NOT NULL,
  sector_revision VARCHAR NOT NULL, listing_count INTEGER NOT NULL, status VARCHAR NOT NULL,
  cursor_listing_id VARCHAR, observed_at TIMESTAMP NOT NULL);
CREATE TABLE IF NOT EXISTS sector_reference_progress (
  manifest_revision VARCHAR PRIMARY KEY, cursor_listing_id VARCHAR, status VARCHAR NOT NULL,
  deferred_retry_id VARCHAR, retry_after_at TIMESTAMP, failure_code VARCHAR,
  observed_workers INTEGER, next_workers INTEGER, transport_policy_hash VARCHAR,
  updated_at TIMESTAMP NOT NULL);
CREATE TABLE IF NOT EXISTS sector_reference_staging (
  manifest_revision VARCHAR NOT NULL, listing_id VARCHAR NOT NULL, provider VARCHAR NOT NULL,
  provider_symbol VARCHAR NOT NULL, sector_name VARCHAR NOT NULL, sector_key VARCHAR,
  payload_hash VARCHAR NOT NULL, evidence_hash VARCHAR NOT NULL, retrieved_at TIMESTAMP NOT NULL,
  PRIMARY KEY (manifest_revision, listing_id));
"""
"""The tables as 0.3.3 made them at each open."""


class EarlierRelease:
    """The writer of 0.3.3, which kept its sectors in the workspace's own file: what the product
    tells the machine's catalog and log stands in the tables instead, as it stood then."""

    def __init__(self) -> None:
        self.given: dict[str, company_sectors.Answer] = {}
        self.from_session: Mapping[str, date] = {}
        self.said_at = company_sectors.UNDATED

    def tell(
        self, database: Path, scheme: str, given: Any, *, said_at: datetime, from_session: Any
    ) -> dict[str, tuple[str, date, int]]:
        self.given = {one.listing_id: one for one in given}
        self.said_at, self.from_session = said_at, from_session
        named = (scheme, company_sectors.ALWAYS, sector_readings.us(said_at))
        return dict.fromkeys(self.given, named)

    def take(
        self,
        database: Path,
        manifest_revision: str,
        attrs: Mapping[str, Any],
        answers: Mapping[str, sector_readings.Named],
        occurred_us: int | None = None,
    ) -> None:
        prior = sector_readings.taken(database, answers) if _has_tables(database) else {}
        revision, said_at = attrs["sector_revision"], self.said_at.replace(tzinfo=None)
        current, changes = [], []
        for listing, named in answers.items():
            was, new = prior.get(listing), self.given.pop(listing, None)
            if new is None:
                assert was is not None
                current.append((listing, *was[:6], revision, was.retrieved_at.replace(tzinfo=None)))
                continue
            given_at = sector_readings.moment(named.given_us).replace(tzinfo=None)
            said = (new.source_symbol, new.sector, new.sector_key, new.payload_hash)
            current.append((listing, named.source, *said, new.evidence_hash, revision, given_at))
            if was is None or was.payload_hash != new.payload_hash:
                moved = was is not None and was.sector_name != new.sector
                before = was and was.payload_hash
                name = canonical_hash([listing, named.source, before, new.payload_hash, revision])
                sectors = (was and was.sector_name, new.sector)
                effective = self.from_session.get(listing) if moved else None
                kind = "INSERTED" if was is None else "CORRECTED"
                hashes = (before, new.payload_hash, revision)
                changes.append(
                    (name, listing, named.source, *hashes, kind, said_at, *sectors, effective)
                )
        with closing(open_workspace_database(database, read_only=False)) as store:
            store.execute(DDL)
            for table, rows in (("current", current), ("revision", changes)):
                for row in rows:
                    _write(store, f"sector_classification_{table}", row)
            receipt = (attrs["receipt_hash"], manifest_revision, revision, len(answers))
            _write(store, "sector_reference_receipt", (*receipt, "COMPLETED", None, said_at))

    @staticmethod
    def progress(database: Path, manifest_revision: str) -> dict[str, Any] | None:
        if not _has_tables(database):
            return None
        with closing(open_workspace_database(database, read_only=True)) as store:
            found = store.execute(
                "SELECT max(observed_at) FROM sector_reference_receipt WHERE manifest_revision = ?",
                [manifest_revision],
            ).fetchone()
        assert found is not None
        if found[0] is None:
            return None
        return {"status": "COMPLETED", "failure_code": None, "updated_at": found[0]}


def _write(store: Any, table: str, row: Sequence[Any]) -> None:
    store.execute(f"INSERT OR REPLACE INTO {table} VALUES ({', '.join('?' * len(row))})", row)


def _has_tables(database: Path) -> bool:
    if not database.is_file():
        return False
    with closing(open_workspace_database(database, read_only=True)) as store:
        return bool(table_columns(store, "sector_classification_current"))


@contextmanager
def earlier_release() -> Iterator[None]:
    """Within it a workspace built with no Host keeps its sectors as 0.3.3 kept them."""
    then = EarlierRelease()
    with (
        patch.object(company_sectors, "tell", then.tell),
        patch.object(sector_readings, "take", then.take),
        patch.object(sector_readings, "progress", then.progress),
        patch.object(sector_readings, "waiting", lambda *_: {}),
        patch.object(sector_readings, "wait", lambda *_: None),
        patch.object(sector_readings, "defer", lambda *_: None),
    ):
        yield


def write_back(database: Path, whose: str | None = None) -> None:
    """What the workspace whose store is `database` has in use, in its own file: each list's taking
    is told again, in its order, to the earlier release's writer. A copy in a folder the log does
    not know is the workspace `whose`."""
    if whose is not None:
        with patch.object(world_reads, "workspace", lambda _: whose):
            write_back(database)
        return
    _journal_again(database)
    whose = world_reads.workspace(database)
    taken = [] if whose is None else world_reads._log_rows(
        "SELECT e.subject_id, e.attrs, x.text, e.occurred_us FROM event e"
        " JOIN event_text x USING (seq) WHERE e.type = ? AND e.workspace_id = ? ORDER BY e.seq",
        (sector_readings.TAKEN, whose),
    )  # fmt: skip
    then, told = EarlierRelease(), []
    for manifest, attrs, text, occurred_us in taken:
        answers = json.loads(text).items()
        named = {one: sector_readings._named(of) for one, of in answers}
        said = company_sectors.answers(database, named)
        told.append((manifest, json.loads(attrs), named, occurred_us, said))
    for manifest, attrs, named, occurred_us, said in told:
        given = [
            company_sectors.Answer(
                one, row["sector"], row["sector_key"], row["source_symbol"],
                row["payload_hash"], row["evidence_hash"],
            )
            for one, row in said.items()
        ]  # fmt: skip
        changed = {one: row["valid_from"] for one, row in said.items() if row["kind"] == "changed"}
        at = sector_readings.moment(occurred_us)
        then.tell(database, "", given, said_at=at, from_session=changed)
        then.take(database, manifest, attrs, named)


def taken_too(source: Path, workspace_id: str) -> None:
    """The sectors the lists of `source` took, told of another workspace too, whose research input
    is to be bound from that source. The product binds an input from its own workspace alone."""
    of = "workspace_id = ? AND type = ? ORDER BY seq"
    told = world_reads._log_rows(
        "SELECT e.subject_id, e.occurred_us, e.attrs, x.text FROM event e"
        f" JOIN event_text x USING (seq) WHERE {of}",
        (world_reads.workspace(source), sector_readings.TAKEN),
    )
    names = ("subject", "occurred_us", "attrs", "text")
    given = [{"type": sector_readings.TAKEN, **dict(zip(names, one, strict=True))} for one in told]
    sector_readings.bring(workspace_id, given)


def _journal_again(database: Path) -> None:
    """The workspace's own records that a publish took, back in its journal as if none had."""
    with closing(open_workspace_database(database, read_only=False)) as store:
        for table in own_records.KINDS:
            key = own_records.KINDS[table].key
            waiting = own_record_rows.journaled(store, table).select(key).to_pylist()
            with own_records.placed(store, database, table) as rows:
                held = store.sql(f"FROM {rows}").to_arrow_table().to_pylist()
            gone = [one for one in held if {name: one[name] for name in key} not in waiting]
            own_records.record(store, table, gone)


def bring_at_open() -> None:
    """From now on a session of this process that opens a copy brings its sectors and its Panels'
    documents over before it serves, right after its prices, in place of the upgrade the person
    would be asked for."""
    from alphalattice.control.product_host.composition import application_session as opened
    from alphalattice.control.product_host.upgrades import store_move

    if isinstance(opened.world, SimpleNamespace):
        return
    owed = store_move.owed

    def publish_pending(database: Path, workspace_id: str) -> Any:
        found = world.publish_pending(database, workspace_id)
        if history.recording():  # a session with no Host brings nothing, as the product's own open
            bring(database, workspace_id)
            documents_on_log(database.parent, workspace_id)
        return found

    def owed_beside(root: Path, log: Any, workspace: Path) -> Any:
        found = owed(root, log, workspace)
        plan = found.plan if isinstance(found, store_move.StoreMove) else None
        ours = {"company-sectors", "list-sectors", "proof-documents"}
        return None if plan is not None and ours.issuperset(plan.families) else found

    replace_for_good(opened, "world", SimpleNamespace(publish_pending=publish_pending))
    replace_for_good(store_move, "owed", owed_beside)


def bring_apart(workspace: Path, root: Path) -> None:
    """Bring a copy's sectors over to the data root of the Host that another process will serve it
    on."""
    database = workspace / "market-data.duckdb"
    if not _has_tables(database):
        return
    with history.own_root(root):
        history.open_history(str(named_workspace_id(workspace)), workspace.name, workspace)
        try:
            world.publish_pending(database, str(named_workspace_id(workspace)))
            bring(database, str(named_workspace_id(workspace)))
        finally:
            history.close_history()


def bring(database: Path, workspace_id: str) -> None:
    """Bring an earlier release's tables of sectors over to the machine this process holds, as the
    upgrade does once it is asked for."""
    if not _has_tables(database):
        return

    @contextmanager
    def source() -> Iterator[Any]:
        with closing(open_workspace_database(database, read_only=True)) as store:
            yield store

    def port() -> Any:
        found = history.store()
        assert found is not None
        return found

    with tempfile.TemporaryDirectory() as folder:
        moving = Moving(workspace_id, Path(folder), port, source)
        families = company_sectors_move.moved_family(), company_sectors_move.told_family()
        for family in families:
            family.carry(moving)
            assert all(old == new for old, new in family.proof(moving))
        for family in families:
            family.take(moving)
    with closing(open_workspace_database(database, read_only=False)) as store:
        for table in company_sectors_move.TABLES:
            store.execute(f"DROP TABLE IF EXISTS {table}")
