"""One-workspace DuckDB owner for raw observations, action evidence, and snapshots."""

from __future__ import annotations

import functools
import json
import math
import sqlite3
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from contextlib import (
    AbstractContextManager,
    ExitStack,
    closing,
    contextmanager,
    nullcontext,
    suppress,
)
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, timedelta
from itertools import chain, groupby, pairwise
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, NamedTuple, Protocol, TypeVar, cast, overload
from uuid import uuid4

import duckdb
import numpy as np
import pyarrow as pa
from pyarrow import compute as pc

from alphalattice.capabilities.domain_contracts.arrow_identity import (
    canonical_utf8_row_list_wire,
    canonical_utf8_row_list_wires,
    float64_json_values,
    utf8_value_hashes,
)
from alphalattice.capabilities.domain_contracts.bounded_memo import (
    STAGE_WIRE_BYTES,
    BoundedMemo,
    ScopedStageDigests,
    open_stage_digests,
    open_task_digests,
    stage_canonical_digest,
    stage_digest,
)
from alphalattice.capabilities.domain_contracts.spans import span
from alphalattice.control.workspace_runtime.database import (
    WorkspaceConnection,
    WorkspaceDatabase,
    WorkspaceRepository,
    catalog_answer,
    checkpoint_workspace_database,
    install_workspace_schema,
    open_workspace_database,
    table_info,
)
from alphalattice.control.workspace_runtime.reader_threads import sql_row_hashes
from alphalattice.control.workspace_runtime.storage.readiness import (
    WorkspaceReadinessRecord,
    WorkspaceReadinessRepository,
)
from alphalattice.control.workspace_runtime.verified_facts import (
    ensure_year_fact_schema,
    forget_year_facts,
    full_proof,
    record_year_facts_by_scope,
    year_facts_by_scope,
)
from alphalattice.foundation.market_data_ops.publication.projection import (
    ADJUSTED_CLOSE_DIAGNOSTIC_POLICY_HASH,
    _canonical_hash,
    action_set_hash,
    adjusted_close_observation_wire,
    provider_adjusted_close_column_wire,
    raw_bar_observation_wire,
    raw_bar_revision_wire,
    raw_bar_wire_overrides,
    retracted_action_revision_wire,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    DataHealthReport,
    FailureEvidence,
    HealthSubject,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.membership import (
    MembershipEvent,
    MembershipSchedule,
    UniverseBootstrapRecord,
    UniverseSourceObservation,
    membership_effective_session,
    resolve_membership_schedule,
    standing_events,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import (
    SanitizedBatch,
    SanitizedColumns,
    raw_bar_columns,
)
from alphalattice.foundation.market_data_ops.storage import market_snapshots, world_reads
from alphalattice.foundation.market_data_ops.storage import world as world_tables
from alphalattice.foundation.market_data_ops.storage.action_audit import (
    ActionAuditObservation,
    ActionAuditScopeInsufficient,
    AdjustedAppendScale,
    AdjustedHistory,
    adjusted_return_changes,
    adjusted_stage,
    audited_natural_keys,
    closed_years,
    mapping_in_force,
    receipt_payload,
    record_series_revisions,
    rescaled,
    standing,
    tail_rescale,
)
from alphalattice.foundation.market_data_ops.storage.rebase import (
    RawBarRebase,
    declare_rebases,
    ex_date_deltas,
    unrebased,
    watermark,
)
from alphalattice.foundation.market_data_ops.storage.universe_workspace import (
    UniverseWorkspaceReader,
    _table_exists,
    _utc_aware,
    _utc_naive,
    bootstrap_values,
    manifest_values,
    membership_values,
)
from alphalattice.kernel import storage
from alphalattice.kernel.clock import observation_time, utc_now
from alphalattice.kernel.identity import (
    blake3_digest,
    canonical_json,
    identity_blake3,
    tagged_blake3,
)


def _evidence_number(value: float | None) -> object:
    """Keep the JSON distinctions that ordinary numeric equality would collapse."""
    return value.hex() if type(value) is float else (type(value), value)


FeaturePersistenceTimingSink = Callable[[str, float], None]
_ONBOARDING_ACTIONS = ", ".join(item.name for item in fields(CorporateActionEvent))
_RAW_BAR_READ_ROWS: Final = market_snapshots.RECORD_BATCH_ROWS
_MAPPING_EVIDENCE_COLUMNS = ("provider_symbol", "effective_from", "effective_to", "lifecycle_state")
_ACTION_EVIDENCE_COLUMNS = ("effective_date", "action_kind", "payload_hash", "status")
_ACTION_REVISION_COLUMNS = (
    "effective_date",
    "action_kind",
    "revision_kind",
    "prior_payload_hash",
    "next_payload_hash",
)
_hash_evidence_wire = functools.partial(stage_canonical_digest, already_encoded=True)


FeaturePersistenceSqlProfiler = Callable[
    [duckdb.DuckDBPyConnection, str], AbstractContextManager[None]
]

_SOURCE_OBSERVATION_TABLE = """
    CREATE TABLE IF NOT EXISTS universe_source_observation (
        observation_hash VARCHAR PRIMARY KEY,
        market_profile_id VARCHAR NOT NULL,
        observed_at TIMESTAMP NOT NULL,
        previous_observed_at TIMESTAMP,
        candidate_membership_hash VARCHAR NOT NULL,
        source_identity_hash VARCHAR NOT NULL,
        first_eligible_session DATE NOT NULL
    )
"""
_WAITING_LIST_TABLE = """
    CREATE TABLE IF NOT EXISTS universe_waiting_list (
        market_profile_id VARCHAR PRIMARY KEY,
        candidate_manifest_json VARCHAR NOT NULL,
        read_on_json VARCHAR NOT NULL,
        settled BOOLEAN NOT NULL
    )
"""


class WaitingUniverseList(NamedTuple):
    """A list that differs from the approved one while no one is asked about it.

    Attributes:
        document: The candidates as the index's own page gave them last.
        read_on: The trading days that read this very list in turn, the first one first.
        settled: Whether the next update takes it.
    """

    document: dict[str, object]
    read_on: tuple[date, ...]
    settled: bool


_MEMBERSHIP_COLUMNS: Final = (
    ("event_hash", pa.string()),
    ("market_profile_id", pa.string()),
    ("sequence", pa.int32()),
    ("listing_id", pa.string()),
    ("event_kind", pa.string()),
    ("effective_session", pa.date32()),
    ("observed_at", pa.timestamp("us")),
    ("decided_at", pa.timestamp("us")),
    ("authority", pa.string()),
    ("reference_hash", pa.string()),
    ("manifest_revision", pa.string()),
)
"""universe_membership_event's columns in order, with the types `membership_values` fills."""


def _membership_rows(events: Sequence[MembershipEvent]) -> pa.Table:
    """The events as universe_membership_event's rows, in its column order and types."""
    columns = zip(*(membership_values(event) for event in events), strict=True)
    return pa.table(
        {
            name: pa.array(column, kind)
            for (name, kind), column in zip(_MEMBERSHIP_COLUMNS, columns, strict=True)
        }
    )


def failure_writes(
    failures: Iterable[FailureEvidence],
) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
    """What a failure written at a time leaves, as two row sets: each distinct provider attempt
    once (attempt id, listing, code, range start and end, observed time), the first as its
    conflict clause keeps it, and each listing's review (listing, code, observed time) from its
    last failure, as one update per failure in turn leaves it."""
    rows = [
        (
            _canonical_hash(
                [item.listing_id, item.failure_code, item.range_start, item.range_end, seen]
            ),
            item.listing_id,
            item.failure_code,
            item.range_start,
            item.range_end,
            seen,
        )
        for item in failures
        for seen in (_utc_naive(item.observed_at),)
    ]
    reviews = _last_by_key([(listing, code, seen) for _, listing, code, _, _, seen in rows])
    return _first_by_key(rows), reviews


@contextmanager
def _staged_rows(
    connection: duckdb.DuckDBPyConnection,
    name: str,
    columns: Mapping[str, pa.Array] | pa.Table,
) -> Iterator[str]:
    """Offer a bounded row set to DuckDB as one relation.

    DuckDB runs `executemany`, and a Python loop around `execute`, one statement
    per row: measured on a real workspace that is 79 us per row into a plain
    table and 923 us per row when the target carries a key and the statement an
    `ON CONFLICT` clause, because each row then takes its own index probe. The
    same rows offered as one relation cost 3.1 us each. Callers keep their
    conflict clause, so what is inserted and what is skipped is unchanged.
    """
    connection.register(name, columns if isinstance(columns, pa.Table) else pa.table(dict(columns)))
    try:
        yield name
    finally:
        connection.unregister(name)


def _last_by_key(
    items: Sequence[tuple[object, ...]], key_index: int = 0
) -> list[tuple[object, ...]]:
    """Keep the last row per key, which is what `DO UPDATE` in a loop leaves."""
    collapsed: dict[object, tuple[object, ...]] = {}
    for item in items:
        collapsed[item[key_index]] = item
    return list(collapsed.values())


def _first_by_key(
    items: Sequence[tuple[object, ...]], key_index: int = 0
) -> list[tuple[object, ...]]:
    """Keep the first row per key, which is what `DO NOTHING` in a loop leaves."""
    collapsed: dict[object, tuple[object, ...]] = {}
    for item in items:
        collapsed.setdefault(item[key_index], item)
    return list(collapsed.values())


_STANDING_MAPPINGS: Final = """
    SELECT listing_id, provider_symbol FROM provider_symbol_mapping
    WHERE effective_from <= $as_of::DATE
    AND (effective_to IS NULL OR effective_to >= $as_of::DATE)
    QUALIFY row_number() OVER (PARTITION BY listing_id ORDER BY effective_from DESC) = 1
    AND provider = $provider AND lifecycle_state = 'ACTIVE'
"""
"""Each listing's ticker where the mapping in force on a list's date (`_mapping_in_force`), over
every provider, is this provider's. A list that names the same ticker writes no second mapping, so
what was audited under the first is still proved by it."""


def _manifest_registered(
    connection: duckdb.DuckDBPyConnection,
    manifest: UniverseManifest,
    *,
    selected: bool,
    identities: Sequence[tuple[object, ...]],
    members: Sequence[tuple[object, ...]],
) -> bool:
    """Whether each of `bootstrap`'s registration statements would write nothing: the profile
    and manifest rows hold the values their conflict clauses compare, every listing its
    identity, mapping key and quality row, and every member its manifest row. Each condition is
    its statement's own, so a false answer runs them and a true one leaves what they would."""
    profile = manifest.profile
    values = manifest_values(manifest)
    with (
        _staged_rows(
            connection,
            "registered_identity_stage",
            {
                "listing_id": pa.array([str(row[0]) for row in identities], pa.string()),
                "display_symbol": pa.array([str(row[1]) for row in identities], pa.string()),
                "mic": pa.array([str(row[2]) for row in identities], pa.string()),
                "issuer_external_id": pa.array(
                    [None if row[3] is None else str(row[3]) for row in identities], pa.string()
                ),
            },
        ) as identity,
        _staged_rows(
            connection,
            "registered_member_stage",
            {
                "listing_id": pa.array([str(row[0]) for row in members], pa.string()),
                "provider_symbol": pa.array([str(row[1]) for row in members], pa.string()),
            },
        ) as member,
    ):
        (held,) = storage.first(
            connection.execute(
                f"""
                SELECT EXISTS (
                    SELECT 1 FROM market_profile WHERE market_profile_id = $profile
                    AND ROW(display_name, provider, daily_price_basis, data_validity_class)
                    IS NOT DISTINCT FROM ROW($display_name, $provider, $basis, $validity)
                ) AND ($selected OR EXISTS (
                    SELECT 1 FROM universe_manifest WHERE manifest_id = $manifest
                    AND ROW(
                        as_of_date, revision_sha256, listing_count, universe_membership_basis,
                        is_point_in_time_historical, membership_fingerprint,
                        qualification_policy_hash, universe_policy_type,
                        universe_components_json, survivorship_bias_warning,
                        research_use_class, qualification_obligations_json, membership_sha256
                    ) IS NOT DISTINCT FROM ROW(
                        $as_of::DATE, $revision, $count, $basis_kind, $point_in_time,
                        $fingerprint, $qualification, $policy, $components, $survivorship,
                        $research_use, $obligations, $membership
                    )
                )) AND NOT EXISTS (
                    SELECT 1 FROM {identity} s ANTI JOIN listing l
                    ON l.listing_id = s.listing_id
                    AND ROW(l.display_symbol, l.mic, l.issuer_external_id)
                    IS NOT DISTINCT FROM ROW(s.display_symbol, s.mic, s.issuer_external_id)
                ) AND NOT EXISTS (
                    SELECT 1 FROM {member} s ANTI JOIN provider_symbol_mapping m
                    ON m.listing_id = s.listing_id AND m.provider = $provider
                    AND m.effective_from = $as_of::DATE
                    ANTI JOIN ({_STANDING_MAPPINGS}) k
                    ON k.listing_id = s.listing_id AND k.provider_symbol = s.provider_symbol
                ) AND NOT EXISTS (
                    SELECT 1 FROM {member} s ANTI JOIN data_quality q USING (listing_id)
                ) AND ($selected OR NOT EXISTS (
                    SELECT 1 FROM {member} s ANTI JOIN universe_manifest_listing u
                    ON u.manifest_id = $manifest AND u.listing_id = s.listing_id
                ))
                """,
                {
                    "profile": profile.market_profile_id,
                    "display_name": profile.display_name,
                    "provider": profile.provider,
                    "basis": profile.daily_price_basis,
                    "validity": profile.data_validity_class,
                    "selected": selected,
                    "manifest": manifest.manifest_id,
                    "as_of": values[2],
                    "revision": values[3],
                    "count": values[5],
                    "basis_kind": values[6],
                    "point_in_time": values[7],
                    "fingerprint": values[8],
                    "qualification": values[9],
                    "policy": values[10],
                    "components": values[11],
                    "survivorship": values[12],
                    "research_use": values[13],
                    "obligations": values[14],
                    "membership": values[15],
                },
            )
        )
    return bool(held)


MARKET_DELTA: Final = (
    "CREATE SEQUENCE IF NOT EXISTS market_delta_seq",
    """
    CREATE TABLE IF NOT EXISTS market_delta (
        seq BIGINT NOT NULL,
        kind VARCHAR NOT NULL,
        listing_id VARCHAR,
        provider VARCHAR,
        day DATE,
        scope VARCHAR,
        observed_at TIMESTAMP NOT NULL,
        revision_id VARCHAR,
        row_key VARCHAR
    )
    """,
    "ALTER TABLE market_delta ADD COLUMN IF NOT EXISTS row_key VARCHAR",
    "ALTER TABLE market_profile ADD COLUMN IF NOT EXISTS input_revision VARCHAR",
    "ALTER TABLE bar_revision ADD COLUMN IF NOT EXISTS reapplied_seq BIGINT",
    "ALTER TABLE corporate_action_revision ADD COLUMN IF NOT EXISTS reapplied_seq BIGINT",
)
"""The market data writers' journal of what they wrote that world has not published: rows written
in each write's own transaction, so it holds exactly the committed, unpublished writes. A row
names its kind (world.JOURNAL_KINDS), when its writer observed the write, and the exact key it
changed: a listing, provider and day of bars or actions; a bar or action revision it appended, by
its `revision_id`; under its market profile (`scope`), a listing whose own row changed, or one of
its provider symbol mappings, by provider and effective date (`day`); or a market profile whose
profile-wide reference or universe rows changed (`listing_id` NULL). A publish takes the rows it
names, in `seq` order, and deletes the journal through the last; no PRIMARY KEY, as a table
written in bulk."""

COLUMNS: Final = "seq, kind, listing_id, provider, day, scope, observed_at, revision_id"

_MAINTENANCE_FINGERPRINTS: BoundedMemo[tuple[object, ...], str] = BoundedMemo()
_SOURCE_WATERMARKS: BoundedMemo[tuple[object, ...], tuple[object, dict[str, object]]] = (
    BoundedMemo()
)

_REFUSED_UNITS: Final = frozenset({"RAW_FAILED", "QUALITY_INELIGIBLE", "AUDIT_FAILED"})
"""The onboarding unit states that end a unit refused: its onboarding never publishes it."""

MARKET_TABLES: Final = (
    "market_profile",
    "universe_manifest",
    "universe_manifest_listing",
    "universe_bootstrap",
    "universe_membership_event",
    "listing",
    "provider_symbol_mapping",
    "raw_daily_bar_current",
    "bar_revision",
    "corporate_action_current",
    "corporate_action_revision",
    "onboarding_raw_stage",
    "onboarding_action_stage",
    "action_audit_receipt",
    "provider_adjusted_close_current",
    "provider_adjusted_series_revision",
    "verified_year_fact",
    "data_quality",
    "provider_attempt",
    "remediation_execution",
    "feature_input_admission",
    "listing_quarantine",
    "listing_quarantine_withdrawal",
    "feature_input_agent_case",
    "feature_input_provider_deferred",
    "current_universe_onboarding",
    "current_universe_onboarding_listing",
    "current_universe_hydration_deferred",
    "current_universe_quality_admission",
    "current_universe_maintenance",
    "current_universe_maintenance_listing",
    "workspace_readiness",
    "manifest_transition",
    "feature_universe_rebuild_requirement",
    "feature_daily_revision",
    "feature_ineligibility_run",
    "feature_materialization_receipt",
    "market_reference_current",
    "sector_classification_current",
    "sector_classification_revision",
    "sector_reference_receipt",
    "sector_reference_progress",
    "sector_reference_staging",
    "workspace_token_bucket",
    "sector_panel_rebuild_requirement",
    "panel_factor_availability",
    "panel_factor_availability_revision",
    "panel_cross_section_availability",
    "panel_cross_section_availability_revision",
    "panel_materialization_receipt",
    "active_feature_panel_binding",
    "feature_panel_snapshot_manifest",
    "market_delta",
)
"""The tables bootstrap declares itself or through its three schema installers."""


def _ensure_market_journal(connection: duckdb.DuckDBPyConnection) -> None:
    """Install the journal and input revision together when a workspace lacks their shape."""

    def held() -> bool:
        ready = storage.first(
            connection.execute(
                "SELECT EXISTS (SELECT 1 FROM duckdb_columns()"
                " WHERE database_name = current_database() AND schema_name = 'main'"
                " AND table_name = 'market_delta' AND column_name = 'row_key')"
                " AND EXISTS (SELECT 1 FROM duckdb_columns()"
                " WHERE database_name = current_database() AND schema_name = 'main'"
                " AND table_name = 'market_profile' AND column_name = 'input_revision')"
                " AND (SELECT count(*) FROM duckdb_columns()"
                " WHERE database_name = current_database() AND schema_name = 'main'"
                " AND table_name IN ('bar_revision', 'corporate_action_revision')"
                " AND column_name = 'reapplied_seq') = 2"
                " AND EXISTS (SELECT 1 FROM duckdb_sequences()"
                " WHERE database_name = current_database() AND schema_name = 'main'"
                " AND sequence_name = 'market_delta_seq')"
            )
        )
        return ready is not None and bool(ready[0])

    if catalog_answer(connection, "market_journal", held):
        return
    for statement in MARKET_DELTA:
        connection.execute(statement)


def record_delta(
    connection: duckdb.DuckDBPyConnection,
    kind: str,
    rows: str,
    date_column: str,
    observed_at: datetime | None,
    *,
    row_key: str = "NULL",
    revisions: pa.Table | None = None,
) -> None:
    """Journal (MARKET_DELTA) the market rows a write changed, in the write's open transaction:
    `rows`, a relation of their listing_id, provider and `date_column`, one journal row per
    distinct key, observed at `observed_at`, or with None at each row's own `observed_at`
    column (one write of several, each with its own time). `row_key` names a raw row with the
    empty string or an action with its kind. Adjusted closes leave it null because they do not
    add a raw row to the watermark. `revisions`, the revision_id and observed_at the same write
    appended (`record_revisions`), are journaled first, in their order, in the same insert:
    the seqs one insert after another gave. A write that also reapplied a known transition
    journals its revisions by `record_revisions` before reapplying it and passes none here,
    since the reapplication's seq falls between theirs and the keys'.
    """
    _ensure_market_journal(connection)
    observed = "observed_at" if observed_at is None else "?::TIMESTAMP"
    changed = (
        f"SELECT 1 AS part, NULL::BIGINT AS place, listing_id, provider, day, observed,"
        f" NULL AS revision_id, key FROM (SELECT DISTINCT listing_id, provider,"
        f" {date_column} AS day, {row_key} AS key, {observed} AS observed FROM ({rows}))"
    )
    parameters = [kind] if observed_at is None else [kind, _utc_naive(observed_at)]
    with ExitStack() as staged:
        if revisions is not None and revisions.num_rows:
            appended = staged.enter_context(
                _staged_rows(
                    connection,
                    "market_revision_ids",
                    {
                        "place": pa.array(range(revisions.num_rows), pa.int64()),
                        "revision_id": revisions.column("revision_id"),
                        "observed_at": revisions.column("observed_at"),
                    },
                )
            )
            changed = (
                "SELECT 0 AS part, place, NULL AS listing_id, NULL AS provider, NULL AS day,"
                " observed_at AS observed, revision_id, NULL AS key"
                f" FROM {appended} UNION ALL {changed}"
            )
        journaled = connection.execute(
            f"INSERT INTO market_delta ({COLUMNS}, row_key)"
            " SELECT nextval('market_delta_seq'), ?, listing_id, provider, day, NULL, observed,"
            f" revision_id, key FROM ({changed} ORDER BY part, place)"
            " RETURNING listing_id IS NOT NULL AS keyed",
            parameters,
        ).fetchnumpy()["keyed"]
    if journaled.any():
        _record_input_revision(connection)


def _record_input_revision(connection: duckdb.DuckDBPyConnection) -> None:
    """Mark every Market profile that can read these shared source rows in this transaction."""
    connection.execute("UPDATE market_profile SET input_revision = ?", [uuid4().hex])


def record_scope(
    connection: duckdb.DuckDBPyConnection,
    kind: str,
    market_profile_id: str,
    observed_at: datetime,
    keys: Sequence[tuple[str, str | None, date | None]] = (),
) -> None:
    """Journal (MARKET_DELTA) a write of a market profile's reference or universe rows, in the
    write's open transaction: one row per key it changed, in their order, a listing's own row
    (listing, None, None) or a provider symbol mapping (listing, provider, effective date), or
    one profile-wide row without `keys`."""
    _ensure_market_journal(connection)
    rows = keys or ((None, None, None),)
    with _staged_rows(
        connection,
        "market_scope_keys",
        {
            "listing_id": pa.array([key[0] for key in rows], pa.string()),
            "provider": pa.array([key[1] for key in rows], pa.string()),
            "day": pa.array([key[2] for key in rows], pa.date32()),
        },
    ) as staged:
        connection.execute(
            f"INSERT INTO market_delta ({COLUMNS})"
            " SELECT nextval('market_delta_seq'), ?, listing_id, provider, day, ?, ?, NULL"
            f" FROM {staged}",
            [kind, market_profile_id, _utc_naive(observed_at)],
        ).complete()


def record_revisions(
    connection: duckdb.DuckDBPyConnection,
    kind: str,
    revision_ids: Sequence[str] | pa.ChunkedArray,
    observed_at: datetime | pa.ChunkedArray,
) -> None:
    """Journal (MARKET_DELTA) the bar or action revisions a write appended, by their ids, in the
    write's open transaction: only those its insert added, never one the table already held, as a
    correction repeated after its revert names again. `observed_at` is their one time, or each
    id's own beside it."""
    if not len(revision_ids):
        return
    _ensure_market_journal(connection)
    ids = revision_ids if isinstance(revision_ids, pa.ChunkedArray) else pa.array(revision_ids)
    times = (
        observed_at
        if isinstance(observed_at, pa.ChunkedArray)
        else pa.repeat(pa.scalar(_utc_naive(observed_at), pa.timestamp("us")), len(ids))
    )
    with _staged_rows(
        connection, "market_revision_ids", {"revision_id": ids, "observed_at": times}
    ) as staged:
        connection.execute(
            f"INSERT INTO market_delta ({COLUMNS})"
            " SELECT nextval('market_delta_seq'), ?, NULL, NULL, NULL, NULL, observed_at,"
            f" revision_id FROM {staged}",
            [kind],
        ).complete()


def _record_reapplications(
    connection: duckdb.DuckDBPyConnection,
    table: str,
    revision_ids: str,
    parameters: Sequence[object],
) -> None:
    """Record a change that reused an already appended transition instead of adding a revision.

    The original revision keeps its identity and observed time. The journal sequence records
    which of a key's known transitions its writer reapplied most recently.
    """
    _ensure_market_journal(connection)
    connection.execute(
        f"UPDATE {table} SET reapplied_seq = nextval('market_delta_seq')"
        f" WHERE revision_id IN ({revision_ids})",
        parameters,
    )


def _record_events(
    connection: duckdb.DuckDBPyConnection,
    events: Sequence[CorporateActionEvent],
    observed_at: Mapping[str, datetime],
) -> None:
    """Journal the actions a write changed one by one (`record_delta`), each at its listing's
    observed time."""
    if not events:
        return
    name = "changed_action_keys"
    with _staged_rows(
        connection,
        name,
        {
            "listing_id": pa.array([e.listing_id for e in events], pa.string()),
            "provider": pa.array([e.provider for e in events], pa.string()),
            "effective_date": pa.array([e.effective_date for e in events], pa.date32()),
            "action_kind": pa.array([e.action_kind for e in events], pa.string()),
            "observed_at": pa.array(
                [observed_at[e.listing_id] for e in events], pa.timestamp("us")
            ),
        },
    ):
        record_delta(
            connection, "actions", f"FROM {name}", "effective_date", None, row_key="action_kind"
        )


def _action_hash(event: CorporateActionEvent) -> str:
    return _canonical_hash(
        {
            "listing_id": event.listing_id,
            "provider": event.provider,
            "effective_date": event.effective_date,
            "action_kind": event.action_kind,
            "new_shares_per_old_share": event.new_shares_per_old_share,
            "cash_amount": event.cash_amount,
            "provisional": event.provisional,
            "provenance": event.provenance,
        }
    )


@dataclass(frozen=True)
class ActionAuditReceipt:
    """Seal the evidence and diagnostic scope of one corporate-action audit."""

    receipt_hash: str
    listing_id: str
    provider: str
    manifest_revision: str
    mapping_revision: str
    requested_as_of: date
    history_start: date
    history_end: date
    raw_evidence_hash: str
    action_set_hash: str
    action_evidence_hash: str
    provider_adjusted_close_evidence_hash: str | None
    max_adjusted_close_difference_bps: float | None
    adjusted_close_mismatch_count: int | None
    first_adjusted_close_mismatch_session: date | None
    diagnostic_policy_hash: str | None
    observed_at: datetime


_RECEIPT_COLUMNS = tuple(field.name for field in fields(ActionAuditReceipt))


@dataclass(frozen=True)
class ProviderAdjustedSeriesRevision:
    """One series-level receipt; backward restatements never create row revisions."""

    receipt_hash: str
    listing_id: str
    provider: str
    prior_series_hash: str | None
    next_series_hash: str
    scope_start: date
    scope_end: date
    full_history: bool
    changed_value_count: int
    changed_return_sessions: tuple[date, ...]
    session_set_changed: bool
    uniform_rescale: bool
    source_receipt_hash: str
    observed_at: datetime
    disclosed: Mapping[str, Any] = field(default_factory=dict)
    """The precision kept, any back-adjustment segments and an exact tail append."""

    @property
    def tail_append(self) -> bool:
        """The writer verified that every prior session and value was retained."""
        return self.disclosed.get("tail_append") is True

    def hashed(self) -> str:
        """Its receipt hash, of what it records; a revision read back gives the one written."""
        return _canonical_hash(self.payload())

    def payload(self) -> dict[str, Any]:
        """What its receipt hash binds."""
        return {
            "listing_id": self.listing_id,
            "provider": self.provider,
            "prior_series_hash": self.prior_series_hash,
            "next_series_hash": self.next_series_hash,
            "scope_start": self.scope_start,
            "scope_end": self.scope_end,
            "full_history": self.full_history,
            "changed_value_count": self.changed_value_count,
            "changed_return_sessions": [item.isoformat() for item in self.changed_return_sessions],
            "session_set_changed": self.session_set_changed,
            "uniform_rescale": self.uniform_rescale,
            "source_receipt_hash": self.source_receipt_hash,
            **self.disclosed,
        }

    @classmethod
    def read(cls, row: Sequence[Any]) -> ProviderAdjustedSeriesRevision:
        """A revision as its row of `_REVISION_COLUMNS` keeps it."""
        return cls(
            str(row[0]),
            str(row[1]),
            str(row[2]),
            None if row[3] is None else str(row[3]),
            str(row[4]),
            row[5],
            row[6],
            bool(row[7]),
            int(row[8]),
            tuple(date.fromisoformat(item) for item in json.loads(str(row[9]))),
            bool(row[10]),
            bool(row[11]),
            str(row[12]),
            _utc_aware(row[13]),
            json.loads(row[14]) if row[14] else {},
        )


_REVISION_COLUMNS = """receipt_hash, listing_id, provider, prior_series_hash, next_series_hash,
    scope_start, scope_end, full_history, changed_value_count, changed_return_sessions_json,
    session_set_changed, uniform_rescale, source_receipt_hash, observed_at, disclosed_json"""


@dataclass(frozen=True)
class FeatureSourceDelta:
    """A bounded, content-addressed source-session delta for feature maintenance."""

    listing_id: str
    sessions: tuple[date, ...]
    evidence_hash: str


@dataclass(frozen=True)
class CurrentUniverseOnboardingListing:
    """Record one listing's progress through current-universe onboarding."""

    onboarding_id: str
    listing_id: str
    symbol: str
    calendar_id: str
    state: str
    failure_code: str | None
    raw_through: date | None
    updated_at: datetime


@dataclass(frozen=True)
class CurrentUniverseOnboardingRun:
    """Track the durable scope and lifecycle of an onboarding run."""

    onboarding_id: str
    candidate_manifest_hash: str
    acquisition_manifest_id: str
    acquisition_manifest_revision: str
    history_start: date
    as_of_session: date
    lifecycle: str
    quality_admission_hash: str | None
    research_manifest_id: str | None
    research_manifest_revision: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class HydrationDeferred:
    """Provider-wide transport pause; never a listing-quality decision."""

    onboarding_id: str
    deferred_retry_id: str
    failure_code: str
    retry_after_at: datetime
    observed_workers: int
    next_workers: int
    affected_listing_set_hash: str
    transport_policy_hash: str
    created_at: datetime


@dataclass(frozen=True)
class CurrentUniverseQualityAdmission:
    """The durable deterministic explanation for one quality-gate decision."""

    onboarding_id: str
    listing_id: str
    eligible: bool
    expected_sessions: int
    observed_sessions: int
    missing_sessions: int
    missing_ratio: float
    maximum_consecutive_gap: int
    reasons: tuple[str, ...]
    evaluated_at: datetime


def _maintenance_retry_grant(
    receipt_hash: Any, wait_until: Any, consumed_at: Any
) -> MaintenanceRetryGrant | None:
    """Read the grant a listing row carries, if any.

    Both the receipt and the wait name the grant (the requeue writes them
    together); a row with only one of them -- or written before the columns
    existed -- holds no grant, so it can neither exempt the unit from the
    attempt budget nor be spent.
    """
    if receipt_hash is None or wait_until is None:
        return None
    return MaintenanceRetryGrant(
        execution_receipt_hash=str(receipt_hash),
        wait_until=_utc_aware(wait_until),
        consumed_at=_utc_aware(consumed_at) if consumed_at is not None else None,
    )


@dataclass(frozen=True)
class _AdjustedRefresh:
    """One listing's refresh of its adjusted series, as the action audit asks it."""

    listing_id: str
    provider: str
    points: Sequence[ProviderAdjustedClosePoint]
    scope_start: date
    scope_end: date
    full_history: bool
    earliest_session: date | None
    receipt: Callable[..., ActionAuditReceipt]
    tolerance: float = 0.0
    actions: Iterable[date] = ()
    implied: Mapping[date, float] = field(default_factory=dict)
    """Each cash dividend's implied adjustment factor, by its ex-date (`_implied_factors`)."""
    append_scale: AdjustedAppendScale | None = None
    settled: date | None = None
    """The newest stored session the source settled since (`settled_session`)."""


ADJUSTED_YEAR = "adjusted_year"
"""The year fact a closed year of a listing's adjusted series is held by: its (session, close)
pairs' digest, recorded by the refresh that read or wrote that year
(`_reconcile_provider_adjusted_series`, the series' only writer)."""
_ADJUSTED_YEAR_BASIS = "provider_adjusted_series.year_blocks.v1"
"""The rule the series and year digests are made by (`_provider_adjusted_series_hash`)."""


def _adjusted_scope(listing_id: str, provider: str) -> str:
    return f"{provider}:{listing_id}"


_RAW_BAR_COLUMNS = (
    "listing_id",
    "provider",
    "session_date",
    "open",
    "high",
    "low",
    "close",
    "volume",
)
"""The durable and staged raw-bar projection in provider field order."""
_ONBOARDING_BARS = ", ".join(_RAW_BAR_COLUMNS)


def _selected_provider_sql(mappings: str = "provider_symbol_mapping") -> str:
    """Each listing's latest provider mapping in `mappings`, ``_provider_for_listing``'s rule,
    for a listing set."""
    return f"""
    WITH selected_provider AS (
        SELECT scope.listing_id, selected.provider
        FROM unnest(?::VARCHAR[]) AS scope(listing_id)
        LEFT JOIN LATERAL (
            SELECT provider FROM {mappings}
            WHERE listing_id = scope.listing_id
            ORDER BY effective_from DESC LIMIT 1
        ) AS selected ON TRUE
    )
"""


def _adjusted_close_scope(tables: Mapping[str, str]) -> str:
    """The same provider, range, and empty listing row for close and session reads."""
    return (
        _selected_provider_sql(tables["mappings"])
        + f""", bounds AS (
        SELECT unnest(?::VARCHAR[]) AS listing_id, unnest(?::DATE[]) AS start_date
    ), scoped_adjusted AS (
        SELECT selected.listing_id, selected.provider, adjusted.session_date,
               adjusted.adjusted_close
        FROM selected_provider AS selected
        JOIN bounds ON bounds.listing_id = selected.listing_id
        LEFT JOIN {tables["adjusted"]} AS adjusted
          ON adjusted.listing_id = selected.listing_id
         AND adjusted.provider = selected.provider
         AND adjusted.session_date BETWEEN bounds.start_date AND ?
    )
"""
    )


def _selected_providers(
    connection: duckdb.DuckDBPyConnection,
    listing_ids: Sequence[str],
    mappings: str = "provider_symbol_mapping",
) -> dict[str, str | None]:
    """Each listing's latest provider mapping by `_selected_provider_sql`, None without one."""
    if not listing_ids:
        return {}
    selected = connection.execute(
        _selected_provider_sql(mappings) + "SELECT listing_id, provider FROM selected_provider",
        [list(listing_ids)],
    ).fetchnumpy()
    return dict(zip(selected["listing_id"].tolist(), selected["provider"].tolist(), strict=True))


_read_market_records = market_snapshots.read_records
_market_records = market_snapshots.records


def _market_evidence_batches(
    connection: duckdb.DuckDBPyConnection, query: str, params: Sequence[object]
) -> dict[str, list[pa.RecordBatch]]:
    """Keep evidence as column slices keyed by listing or by the caller's staged item."""
    by_listing: dict[str, list[pa.RecordBatch]] = {}
    with (
        closing(connection.sql(query, params=params)) as relation,
        relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
    ):
        for batch in reader:
            if not batch.num_rows:
                continue
            listings = batch.column(0).to_numpy(zero_copy_only=False)
            boundaries = np.r_[0, np.flatnonzero(listings[1:] != listings[:-1]) + 1, len(listings)]
            for start, end in pairwise(boundaries):
                by_listing.setdefault(str(listings[start]), []).append(
                    batch.slice(int(start), int(end - start))
                )
    return by_listing


_RAW_AUDIT_TASK_BYTES: Final = 134_217_728
"""Bound the Task's raw-evidence references independently of the stage's canonical wires."""
type _RawAuditRefs = tuple[pa.Table | None, pa.Table | None]
type _RawAuditDigests = BoundedMemo[tuple[object, ...], tuple[_RawAuditRefs, str]]
type _RawAuditAccess = Literal["record", "read"]


def _held_raw_audit_digests(access: _RawAuditAccess | None) -> _RawAuditDigests | None:
    task = open_task_digests() if access is not None else None
    if task is None:
        return None
    slot = ("market.raw_audit_digests",)
    prior = task.get(slot)
    if prior is not None:
        return cast(_RawAuditDigests, prior[0])
    if access != "record":
        return None
    # The Task owns this memo across stages. It retains neither the raw values nor their
    # canonical JSON and is released when the Task's memo clears.
    carried: _RawAuditDigests = BoundedMemo(
        capacity=task.capacity,
        retained_size_estimate=lambda _key, entry: sum(
            refs.get_total_buffer_size() for refs in entry[0] if refs is not None
        ),
        byte_capacity=_RAW_AUDIT_TASK_BYTES,
        owner_lifetime=True,
    )
    task[slot] = carried, ""
    return carried


def _raw_audit_refs(
    parts: Sequence[pa.RecordBatch], provider: str, start: date, end: date
) -> pa.Table | None:
    """Keep only the ordered writer references in a listing's audit window."""
    if not parts:
        return None
    table = pa.Table.from_batches(parts)
    days = table["session_date"]
    matched = pc.and_kleene(
        pc.equal(table["provider"], provider),
        pc.and_kleene(pc.greater_equal(days, start), pc.less_equal(days, end)),
    )
    selected = table.select(table.column_names[2:]).filter(matched)
    return selected if selected.num_rows else None


def _project_raw_audit(
    database: Path,
    carried: _RawAuditDigests,
    ranges: Mapping[str, tuple[str, date, date]],
    current: dict[str, list[pa.RecordBatch]],
    revisions: dict[str, list[pa.RecordBatch]],
    sessions: dict[str, set[date]] | None,
) -> tuple[dict[str, str], dict[str, _RawAuditRefs]]:
    """Compare the writer references before preparing the canonical wire for misses."""
    digested: dict[str, str] = {}
    pending: dict[str, _RawAuditRefs] = {}
    for listing in sorted(ranges):
        window = ranges[listing]
        raw = _raw_audit_refs(current.pop(listing, ()), *window)
        corrections = _raw_audit_refs(revisions.pop(listing, ()), *window)
        refs = raw, corrections
        if sessions is not None and raw is not None:
            days = raw["session_date"].to_numpy(zero_copy_only=False).astype("datetime64[D]")
            sessions[listing].update(days.astype(object))
        previous = carried.get((database, listing, *window))
        if previous is not None and previous[0] == refs:
            digested[listing] = previous[1]
        else:
            pending[listing] = refs
    return digested, pending


def _mapping_in_force(table: pa.Table, as_of_session: date) -> pa.ChunkedArray:
    """Whether each mapping row is in force at the session: begun, and not yet ended."""
    as_of = pa.scalar(as_of_session, pa.date32())
    ends = table.column("effective_to")
    return pc.and_(
        pc.less_equal(table.column("effective_from"), as_of),
        pc.or_kleene(pc.is_null(ends), pc.greater_equal(ends, as_of)),
    )


def _evidence_wire(batches: Sequence[pa.RecordBatch], columns: Sequence[str]) -> str:
    """A listing's existing ordered evidence list, with the key outside its typed rows."""
    if not batches:
        return "[]"
    return canonical_utf8_row_list_wire(pa.Table.from_batches(batches).select(columns)).decode()


def _active_actions(
    batches: Sequence[pa.RecordBatch], listing_id: str, provider: str
) -> tuple[CorporateActionEvent, ...]:
    """The audit's active typed events, selected before constructing the events."""
    return tuple(
        _read_market_records(
            (
                batch.filter(pc.equal(batch.column("status"), "ACTIVE")).select(
                    (
                        "effective_date",
                        "action_kind",
                        "new_shares_per_old_share",
                        "cash_amount",
                        "provisional",
                        "provenance",
                    )
                )
                for batch in batches
            ),
            lambda row: CorporateActionEvent(listing_id, provider, *row),
        )
    )


def _quality_admission(row: tuple[Any, ...]) -> CurrentUniverseQualityAdmission:
    """Convert one stored qualification row into its admission record."""
    return CurrentUniverseQualityAdmission(
        onboarding_id=str(row[0]),
        listing_id=str(row[1]),
        eligible=bool(row[2]),
        expected_sessions=int(row[3]),
        observed_sessions=int(row[4]),
        missing_sessions=int(row[5]),
        missing_ratio=float(row[6]),
        maximum_consecutive_gap=int(row[7]),
        reasons=tuple(str(item) for item in json.loads(str(row[8]))),
        evaluated_at=row[9],
    )


@dataclass(frozen=True)
class QualityGovernanceInputs:
    """What a quality-governance pass reads for a whole listing set, in one read.

    ``admissions``: each listing's newest qualification (the row
    ``latest_quality_admission`` returns), absent when it has none.
    ``raw_close_series``: every listing's raw closes through the target
    session as ``raw_bars`` returns them, projected to
    ``listing_id, session_date, close`` and ordered by listing then session.
    ``actions``: each listing's active actions under its current provider,
    exactly and in the order ``actions`` returns them; a listing without a
    provider mapping is absent, where the per-listing reader raises.
    """

    admissions: Mapping[str, CurrentUniverseQualityAdmission]
    raw_close_series: pa.Table
    actions: Mapping[str, tuple[CorporateActionEvent, ...]]


@dataclass(frozen=True)
class MaintenanceRetryGrant:
    """One attempt past the operation's budget, granted by an elapsed wait.

    Identified by the disposition's execution receipt and the wait instant
    that elapsed: one wait grants one attempt, and the same wait cannot grant
    again. Held until the attempt begins (``consumed_at``); a held grant
    survives batches and restarts because it lives on the listing's row.
    """

    execution_receipt_hash: str
    wait_until: datetime
    consumed_at: datetime | None = None

    @property
    def held(self) -> bool:
        """Report whether this retry grant remains unspent."""
        return self.consumed_at is None


@dataclass(frozen=True)
class CurrentUniverseMaintenanceListing:
    """Record one listing's state in a current-universe maintenance run."""

    maintenance_id: str
    listing_id: str
    symbol: str
    state: str
    failure_code: str | None
    raw_through: date | None
    change_document: dict[str, object] | None
    attempt_count: int
    updated_at: datetime
    retry_grant: MaintenanceRetryGrant | None = None


@dataclass(frozen=True)
class CurrentUniverseMaintenanceRun:
    """Track the durable scope and lifecycle of a maintenance run."""

    maintenance_id: str
    research_manifest_id: str
    research_manifest_revision: str
    as_of_session: date
    lifecycle: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ManifestTransitionRecord:
    """Record a proposed, approved, or activated manifest transition."""

    transition_id: str
    market_profile_id: str
    prior_manifest_revision: str | None
    next_manifest_revision: str | None
    membership_fingerprint: str
    additions: tuple[str, ...]
    removals: tuple[str, ...]
    lifecycle: str
    approved_at: datetime | None
    activated_at: datetime | None
    created_at: datetime
    renamed: tuple[tuple[str, str], ...] = ()
    """Each company it only renames, by its old ticker and its new one."""
    approved_by: Mapping[str, object] | None = None
    """Who approved it: the person, by their consent, or a rule and the yes it stands on; None
    on one nobody has approved and on one an earlier release recorded."""


class ActivationStep(Protocol):
    """A caller's step run inside a manifest's activation, writing state its owner defines."""

    def __call__(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        transition_id: str,
        prior_manifest_revision: str | None,
        next_manifest_revision: str,
        at: datetime,
    ) -> None:
        """Write the owner's state for one activated transition, inside the activation's."""


_Method = TypeVar("_Method", bound=Callable[..., Any])


def create_market_profile(connection: Any) -> None:
    """The market store's profile table, marked as this writer's format: the mark an upgrade
    reads (`market_format`), and a restore writes back for the current workspace it restores."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS market_profile (
            market_profile_id VARCHAR PRIMARY KEY,
            display_name VARCHAR NOT NULL,
            market VARCHAR NOT NULL,
            currency VARCHAR NOT NULL,
            calendar_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            daily_price_basis VARCHAR NOT NULL,
            data_validity_class VARCHAR NOT NULL
        )
        """
    )
    connection.execute(
        f"COMMENT ON TABLE market_profile IS '{world_tables.WORKSPACE_MARKET_FORMAT}'"
    )


def declare_quarantine_withdrawals(connection: duckdb.DuckDBPyConnection) -> None:
    """Allow existing quarantine rows to carry the person's withdrawal record."""
    connection.execute(
        "ALTER TABLE listing_quarantine ADD COLUMN IF NOT EXISTS withdrawal_json VARCHAR"
    )


def ensure_market_schema(connection: duckdb.DuckDBPyConnection) -> None:
    """Declare each table of the market store beside its profile's, by which a workspace is
    made and a backup of one is restored.

    Args:
        connection: Writable connection to a store that holds `create_market_profile`'s table.
    """
    connection.execute(
        """
        ALTER TABLE market_profile
        ADD COLUMN IF NOT EXISTS daily_price_basis VARCHAR DEFAULT 'split_adjusted'
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS universe_manifest (
            manifest_id VARCHAR PRIMARY KEY,
            market_profile_id VARCHAR NOT NULL,
            as_of_date DATE NOT NULL,
            revision_sha256 VARCHAR NOT NULL,
            data_validity_class VARCHAR NOT NULL,
            listing_count INTEGER NOT NULL,
            universe_membership_basis VARCHAR NOT NULL DEFAULT 'CURRENT_ACTIVE_SURVIVORS',
            is_point_in_time_historical BOOLEAN NOT NULL DEFAULT FALSE
        )
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS universe_membership_basis VARCHAR
        DEFAULT 'CURRENT_ACTIVE_SURVIVORS'
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS is_point_in_time_historical BOOLEAN DEFAULT FALSE
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS membership_fingerprint VARCHAR
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS qualification_policy_hash VARCHAR
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS universe_policy_type VARCHAR
        DEFAULT 'CURRENT_SURVIVOR_COMPOSITE'
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS universe_components_json VARCHAR
        DEFAULT '["SP500","NASDAQ100","DJIA"]'
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS survivorship_bias_warning BOOLEAN DEFAULT TRUE
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS research_use_class VARCHAR
        DEFAULT 'CURRENT_UNIVERSE_RESEARCH_ONLY'
        """
    )
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS qualification_obligations_json VARCHAR
        """
    )
    # The members a manifest was registered with, sealed beside its revision, so a
    # read proves the membership it assembles; NULL on a manifest written before.
    connection.execute(
        """
        ALTER TABLE universe_manifest
        ADD COLUMN IF NOT EXISTS membership_sha256 VARCHAR
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS universe_manifest_listing (
            manifest_id VARCHAR NOT NULL,
            listing_id VARCHAR NOT NULL,
            PRIMARY KEY (manifest_id, listing_id)
        )
        """
    )
    # Pending forward membership facts and the standalone workspace's history:
    # one bootstrap cohort per profile, then the events that changed membership.
    # A successful World publish clears the rows it has settled.
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS universe_bootstrap (
            market_profile_id VARCHAR PRIMARY KEY,
            t0_session DATE NOT NULL,
            history_start DATE NOT NULL,
            cohort_hash VARCHAR NOT NULL,
            cohort_listing_ids_json VARCHAR NOT NULL,
            manifest_revision VARCHAR NOT NULL,
            candidate_manifest_hash VARCHAR NOT NULL,
            qualification_policy_hash VARCHAR NOT NULL,
            feature_input_policy_hash VARCHAR NOT NULL,
            source_observed_at TIMESTAMP NOT NULL,
            admitted_at TIMESTAMP NOT NULL,
            panel_snapshot_hash VARCHAR NOT NULL,
            derivation VARCHAR NOT NULL,
            initialization_assumption VARCHAR NOT NULL,
            record_hash VARCHAR NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS universe_membership_event (
            event_hash VARCHAR PRIMARY KEY,
            market_profile_id VARCHAR NOT NULL,
            sequence INTEGER NOT NULL,
            listing_id VARCHAR NOT NULL,
            event_kind VARCHAR NOT NULL,
            effective_session DATE NOT NULL,
            observed_at TIMESTAMP NOT NULL,
            decided_at TIMESTAMP NOT NULL,
            authority VARCHAR NOT NULL,
            reference_hash VARCHAR NOT NULL,
            manifest_revision VARCHAR NOT NULL,
            UNIQUE (market_profile_id, sequence)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS listing (
            listing_id VARCHAR PRIMARY KEY,
            market_profile_id VARCHAR NOT NULL,
            display_symbol VARCHAR NOT NULL,
            mic VARCHAR NOT NULL,
            issuer_external_id VARCHAR,
            UNIQUE (market_profile_id, display_symbol)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS provider_symbol_mapping (
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            provider_symbol VARCHAR NOT NULL,
            effective_from DATE NOT NULL,
            effective_to DATE,
            lifecycle_state VARCHAR NOT NULL,
            PRIMARY KEY (listing_id, provider, effective_from)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_daily_bar_current (
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            session_date DATE NOT NULL,
            open DOUBLE NOT NULL,
            high DOUBLE NOT NULL,
            low DOUBLE NOT NULL,
            close DOUBLE NOT NULL,
            volume BIGINT NOT NULL,
            payload_hash VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL,
            PRIMARY KEY (listing_id, provider, session_date)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS bar_revision (
            revision_id VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            session_date DATE NOT NULL,
            prior_payload_hash VARCHAR NOT NULL,
            next_payload_hash VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL,
            reason VARCHAR NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS corporate_action_current (
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            effective_date DATE NOT NULL,
            action_kind VARCHAR NOT NULL,
            new_shares_per_old_share DOUBLE,
            cash_amount DOUBLE,
            provisional BOOLEAN NOT NULL,
            provenance VARCHAR NOT NULL,
            payload_hash VARCHAR NOT NULL,
            status VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL,
            PRIMARY KEY (listing_id, provider, effective_date, action_kind)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS corporate_action_revision (
            revision_id VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            effective_date DATE NOT NULL,
            action_kind VARCHAR NOT NULL,
            revision_kind VARCHAR NOT NULL,
            prior_payload_hash VARCHAR,
            next_payload_hash VARCHAR,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    # Durable provider payloads awaiting their audit, not canonical market facts.
    # Their existing onboarding/listing identities partition the staging projection.
    connection.execute(
        "CREATE TABLE IF NOT EXISTS onboarding_raw_stage AS SELECT"
        " ''::VARCHAR AS onboarding_id, ''::VARCHAR AS ingestion_id, observed_at, "
        + _ONBOARDING_BARS
        + " FROM raw_daily_bar_current WHERE false"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS onboarding_action_stage AS SELECT"
        " ''::VARCHAR AS onboarding_id, "
        + _ONBOARDING_ACTIONS
        + " FROM corporate_action_current WHERE false"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS action_audit_receipt (
            receipt_hash VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            manifest_revision VARCHAR NOT NULL,
            mapping_revision VARCHAR NOT NULL,
            requested_as_of DATE NOT NULL,
            history_start DATE NOT NULL,
            history_end DATE NOT NULL,
            raw_evidence_hash VARCHAR NOT NULL,
            action_set_hash VARCHAR NOT NULL,
            action_evidence_hash VARCHAR NOT NULL,
            provider_adjusted_close_evidence_hash VARCHAR,
            max_adjusted_close_difference_bps DOUBLE,
            adjusted_close_mismatch_count INTEGER,
            first_adjusted_close_mismatch_session DATE,
            diagnostic_policy_hash VARCHAR,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS provider_adjusted_close_current (
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            session_date DATE NOT NULL,
            adjusted_close DOUBLE NOT NULL,
            payload_hash VARCHAR NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            PRIMARY KEY (listing_id, provider, session_date)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS provider_adjusted_series_revision (
            receipt_hash VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            prior_series_hash VARCHAR,
            next_series_hash VARCHAR NOT NULL,
            scope_start DATE NOT NULL,
            scope_end DATE NOT NULL,
            full_history BOOLEAN NOT NULL,
            changed_value_count INTEGER NOT NULL,
            changed_return_sessions_json VARCHAR NOT NULL,
            session_set_changed BOOLEAN NOT NULL,
            uniform_rescale BOOLEAN NOT NULL,
            source_receipt_hash VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    ensure_year_fact_schema(connection)
    # Old ignored playpen stores may contain a diagnostic column on
    # raw bars and an earlier receipt layout.  Keep them readable, but
    # make all new writes independent from that legacy column.
    connection.execute(
        """
        ALTER TABLE action_audit_receipt
        ADD COLUMN IF NOT EXISTS provider_adjusted_close_evidence_hash VARCHAR;
        ALTER TABLE action_audit_receipt
        ADD COLUMN IF NOT EXISTS max_adjusted_close_difference_bps DOUBLE;
        ALTER TABLE action_audit_receipt
        ADD COLUMN IF NOT EXISTS adjusted_close_mismatch_count INTEGER;
        ALTER TABLE action_audit_receipt
        ADD COLUMN IF NOT EXISTS first_adjusted_close_mismatch_session DATE;
        ALTER TABLE action_audit_receipt
        ADD COLUMN IF NOT EXISTS diagnostic_policy_hash VARCHAR;
        ALTER TABLE provider_adjusted_series_revision
        ADD COLUMN IF NOT EXISTS disclosed_json VARCHAR;
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS data_quality (
            listing_id VARCHAR PRIMARY KEY,
            latest_session DATE,
            quality_state VARCHAR NOT NULL,
            summary VARCHAR NOT NULL,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS provider_attempt (
            attempt_id VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            failure_code VARCHAR,
            range_start DATE NOT NULL,
            range_end DATE NOT NULL,
            outcome VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS remediation_execution (
            proposal_hash VARCHAR PRIMARY KEY,
            option_id VARCHAR NOT NULL,
            executed_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS feature_input_admission (
            admission_hash VARCHAR PRIMARY KEY,
            candidate_manifest_revision VARCHAR NOT NULL,
            research_manifest_id VARCHAR NOT NULL,
            research_manifest_revision VARCHAR NOT NULL,
            quality_policy_hash VARCHAR NOT NULL,
            temporal_identity_hash VARCHAR NOT NULL,
            market_as_of_session DATE NOT NULL,
            knowledge_cutoff_at TIMESTAMP NOT NULL,
            admitted_listing_count INTEGER NOT NULL,
            quarantined_listing_count INTEGER NOT NULL,
            admission_json VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS listing_quarantine (
            quarantine_hash VARCHAR PRIMARY KEY,
            candidate_manifest_revision VARCHAR NOT NULL,
            listing_id VARCHAR NOT NULL,
            reason_codes_json VARCHAR NOT NULL,
            evidence_hash VARCHAR NOT NULL,
            agent_proposal_hash VARCHAR,
            execution_receipt_hash VARCHAR NOT NULL,
            recheck_after_at TIMESTAMP NOT NULL,
            lifecycle VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL,
            cleared_at TIMESTAMP,
            qualification_receipt_hash VARCHAR
        )
        """
    )
    for definition in (
        "effective_session DATE",
        "cleared_effective_session DATE",
        # A row continuing a standing quarantine names the row it
        # continues and carries the typed continuation record; rows
        # written before continuation existed read back with both
        # absent.
        "continued_from_quarantine_hash VARCHAR",
        "continuation_json VARCHAR",
    ):
        connection.execute(f"ALTER TABLE listing_quarantine ADD COLUMN IF NOT EXISTS {definition}")
    declare_quarantine_withdrawals(connection)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS feature_input_agent_case (
            case_token VARCHAR PRIMARY KEY,
            manifest_revision VARCHAR NOT NULL,
            case_kind VARCHAR NOT NULL,
            failure_code VARCHAR NOT NULL,
            evidence_hash VARCHAR NOT NULL,
            listing_ids_json VARCHAR NOT NULL,
            option_catalog_hash VARCHAR NOT NULL,
            rediagnosis_count INTEGER NOT NULL,
            lifecycle VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL
        )
        """
    )
    for definition in (
        "case_json VARCHAR",
        "case_record_hash VARCHAR",
        "resolution_json VARCHAR",
        "resolution_hash VARCHAR",
    ):
        connection.execute(
            f"ALTER TABLE feature_input_agent_case ADD COLUMN IF NOT EXISTS {definition}"
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS feature_input_provider_deferred (
            deferred_retry_id VARCHAR PRIMARY KEY,
            manifest_revision VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            failure_code VARCHAR NOT NULL,
            affected_listing_ids_json VARCHAR NOT NULL,
            retry_after_at TIMESTAMP NOT NULL,
            observed_workers INTEGER NOT NULL,
            next_workers INTEGER NOT NULL,
            evidence_hash VARCHAR NOT NULL,
            policy_hash VARCHAR NOT NULL,
            lifecycle VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL,
            resolved_at TIMESTAMP
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS current_universe_onboarding (
            onboarding_id VARCHAR PRIMARY KEY,
            candidate_manifest_hash VARCHAR NOT NULL,
            candidate_manifest_json VARCHAR NOT NULL,
            acquisition_manifest_id VARCHAR NOT NULL,
            acquisition_manifest_revision VARCHAR NOT NULL,
            history_start DATE NOT NULL,
            as_of_session DATE NOT NULL,
            lifecycle VARCHAR NOT NULL,
            quality_admission_hash VARCHAR,
            research_manifest_id VARCHAR,
            research_manifest_revision VARCHAR,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS current_universe_onboarding_listing (
            onboarding_id VARCHAR NOT NULL,
            listing_id VARCHAR NOT NULL,
            symbol VARCHAR NOT NULL,
            calendar_id VARCHAR NOT NULL,
            state VARCHAR NOT NULL,
            failure_code VARCHAR,
            raw_through DATE,
            updated_at TIMESTAMP NOT NULL,
            PRIMARY KEY (onboarding_id, listing_id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS current_universe_hydration_deferred (
            deferred_retry_id VARCHAR PRIMARY KEY,
            onboarding_id VARCHAR NOT NULL,
            failure_code VARCHAR NOT NULL,
            retry_after_at TIMESTAMP NOT NULL,
            observed_workers INTEGER NOT NULL,
            next_workers INTEGER NOT NULL,
            affected_listing_set_hash VARCHAR NOT NULL,
            transport_policy_hash VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL,
            resolved_at TIMESTAMP
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS current_universe_quality_admission (
            onboarding_id VARCHAR NOT NULL,
            listing_id VARCHAR NOT NULL,
            eligible BOOLEAN NOT NULL,
            expected_sessions INTEGER NOT NULL,
            observed_sessions INTEGER NOT NULL,
            missing_sessions INTEGER NOT NULL,
            missing_ratio DOUBLE NOT NULL,
            maximum_consecutive_gap INTEGER NOT NULL,
            reasons_json VARCHAR NOT NULL,
            evaluated_at TIMESTAMP NOT NULL,
            PRIMARY KEY (onboarding_id, listing_id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS current_universe_maintenance (
            maintenance_id VARCHAR PRIMARY KEY,
            research_manifest_id VARCHAR NOT NULL,
            research_manifest_revision VARCHAR NOT NULL,
            as_of_session DATE NOT NULL,
            lifecycle VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS current_universe_maintenance_listing (
            maintenance_id VARCHAR NOT NULL,
            listing_id VARCHAR NOT NULL,
            symbol VARCHAR NOT NULL,
            state VARCHAR NOT NULL,
            failure_code VARCHAR,
            raw_through DATE,
            change_json VARCHAR,
            updated_at TIMESTAMP NOT NULL,
            PRIMARY KEY (maintenance_id, listing_id)
        )
        """
    )
    connection.execute(
        """
        ALTER TABLE current_universe_maintenance_listing
        ADD COLUMN IF NOT EXISTS change_json VARCHAR
        """
    )
    connection.execute(
        """
        ALTER TABLE current_universe_maintenance_listing
        ADD COLUMN IF NOT EXISTS attempt_count INTEGER DEFAULT 0
        """
    )
    # A governed retry grant lives on the listing's row: the receipt
    # and wait instant that granted it, and when the attempt consumed
    # it. Rows written before grants existed read back without one.
    for definition in (
        "retry_grant_receipt_hash VARCHAR",
        "retry_grant_wait_until TIMESTAMP",
        "retry_grant_consumed_at TIMESTAMP",
    ):
        connection.execute(
            "ALTER TABLE current_universe_maintenance_listing "
            f"ADD COLUMN IF NOT EXISTS {definition}"
        )
    WorkspaceReadinessRepository.ensure_schema(connection)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS manifest_transition (
            transition_id VARCHAR PRIMARY KEY,
            market_profile_id VARCHAR NOT NULL,
            prior_manifest_revision VARCHAR,
            next_manifest_revision VARCHAR,
            membership_fingerprint VARCHAR NOT NULL,
            additions_json VARCHAR NOT NULL,
            removals_json VARCHAR NOT NULL,
            lifecycle VARCHAR NOT NULL,
            approved_at TIMESTAMP,
            activated_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL
        )
        """
    )
    for column in ("renamed_json", "approved_by_json"):
        connection.execute(
            f"ALTER TABLE manifest_transition ADD COLUMN IF NOT EXISTS {column} VARCHAR"
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS feature_universe_rebuild_requirement (
            transition_id VARCHAR PRIMARY KEY,
            prior_manifest_revision VARCHAR,
            next_manifest_revision VARCHAR NOT NULL,
            lifecycle VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP,
            panel_snapshot_hash VARCHAR,
            factor_result_hash VARCHAR,
            factor_slate_hash VARCHAR,
            execution_outcome_hash VARCHAR,
            foundation_hash VARCHAR,
            revision_marker_hash VARCHAR,
            failure_code VARCHAR
        )
        """
    )
    for definition in (
        "updated_at TIMESTAMP",
        "panel_snapshot_hash VARCHAR",
        "factor_result_hash VARCHAR",
        "factor_slate_hash VARCHAR",
        "execution_outcome_hash VARCHAR",
        "foundation_hash VARCHAR",
        "revision_marker_hash VARCHAR",
        "failure_code VARCHAR",
    ):
        connection.execute(
            "ALTER TABLE feature_universe_rebuild_requirement "
            f"ADD COLUMN IF NOT EXISTS {definition}"
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS feature_daily_revision (
            revision_id VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            session_date DATE NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            prior_row_hash VARCHAR NOT NULL,
            next_row_hash VARCHAR NOT NULL,
            revision_reason VARCHAR NOT NULL,
            materialization_receipt_hash VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS feature_ineligibility_run (
            run_id VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            factor_id VARCHAR NOT NULL,
            reason VARCHAR NOT NULL,
            first_session DATE NOT NULL,
            last_session DATE NOT NULL,
            first_observation_count INTEGER NOT NULL,
            observation_cap INTEGER NOT NULL,
            materialization_receipt_hash VARCHAR NOT NULL,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS feature_materialization_receipt (
            receipt_hash VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            range_start DATE NOT NULL,
            range_end DATE NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            raw_input_hash VARCHAR NOT NULL,
            action_set_hash VARCHAR NOT NULL,
            market_reference_revision VARCHAR NOT NULL,
            idempotency_key VARCHAR NOT NULL,
            work_status VARCHAR NOT NULL,
            coverage_summary_json VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS market_reference_current (
            reference_id VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            symbol VARCHAR NOT NULL,
            revision_hash VARCHAR NOT NULL,
            action_audit_receipt_hash VARCHAR,
            latest_session DATE,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sector_classification_current (
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            provider_symbol VARCHAR NOT NULL,
            sector_name VARCHAR NOT NULL,
            sector_key VARCHAR,
            payload_hash VARCHAR NOT NULL,
            evidence_hash VARCHAR NOT NULL,
            sector_revision VARCHAR NOT NULL,
            retrieved_at TIMESTAMP NOT NULL,
            PRIMARY KEY (listing_id, provider)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sector_classification_revision (
            revision_id VARCHAR PRIMARY KEY,
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            prior_payload_hash VARCHAR,
            next_payload_hash VARCHAR NOT NULL,
            sector_revision VARCHAR NOT NULL,
            revision_kind VARCHAR NOT NULL,
            retrieved_at TIMESTAMP NOT NULL
        )
        """
    )
    # A reclassification's Sectors and the session it takes effect from; a row
    # written before the forward rule keeps them NULL and stays in the backfill.
    for definition in (
        "prior_sector_name VARCHAR",
        "sector_name VARCHAR",
        "effective_session DATE",
    ):
        connection.execute(
            f"ALTER TABLE sector_classification_revision ADD COLUMN IF NOT EXISTS {definition}"
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sector_reference_receipt (
            receipt_hash VARCHAR PRIMARY KEY,
            manifest_revision VARCHAR NOT NULL,
            sector_revision VARCHAR NOT NULL,
            listing_count INTEGER NOT NULL,
            status VARCHAR NOT NULL,
            cursor_listing_id VARCHAR,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sector_reference_progress (
            manifest_revision VARCHAR PRIMARY KEY,
            cursor_listing_id VARCHAR,
            status VARCHAR NOT NULL,
            deferred_retry_id VARCHAR,
            retry_after_at TIMESTAMP,
            failure_code VARCHAR,
            observed_workers INTEGER,
            next_workers INTEGER,
            transport_policy_hash VARCHAR,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    for definition in (
        "failure_code VARCHAR",
        "observed_workers INTEGER",
        "next_workers INTEGER",
        "transport_policy_hash VARCHAR",
    ):
        connection.execute(
            f"ALTER TABLE sector_reference_progress ADD COLUMN IF NOT EXISTS {definition}"
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sector_reference_staging (
            manifest_revision VARCHAR NOT NULL,
            listing_id VARCHAR NOT NULL,
            provider VARCHAR NOT NULL,
            provider_symbol VARCHAR NOT NULL,
            sector_name VARCHAR NOT NULL,
            sector_key VARCHAR,
            payload_hash VARCHAR NOT NULL,
            evidence_hash VARCHAR NOT NULL,
            retrieved_at TIMESTAMP NOT NULL,
            PRIMARY KEY (manifest_revision, listing_id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS workspace_token_bucket (
            bucket_id VARCHAR PRIMARY KEY,
            capacity INTEGER NOT NULL,
            available_tokens DOUBLE NOT NULL,
            refill_every_seconds INTEGER NOT NULL,
            last_refilled_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sector_panel_rebuild_requirement (
            requirement_id VARCHAR PRIMARY KEY,
            manifest_revision VARCHAR NOT NULL,
            prior_sector_revision VARCHAR,
            next_sector_revision VARCHAR NOT NULL,
            lifecycle VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS panel_factor_availability (
            manifest_revision VARCHAR NOT NULL,
            sector_revision VARCHAR NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            policy_hash VARCHAR NOT NULL,
            session_date DATE NOT NULL,
            factor_id VARCHAR NOT NULL,
            universe_size INTEGER NOT NULL,
            computed_count INTEGER NOT NULL,
            coverage DOUBLE NOT NULL,
            sector_counts_json VARCHAR NOT NULL,
            winsor_lower DOUBLE,
            winsor_upper DOUBLE,
            residual_median DOUBLE,
            residual_mad DOUBLE,
            status VARCHAR NOT NULL,
            reason VARCHAR,
            panel_hash VARCHAR NOT NULL,
            panel_binding_hash VARCHAR NOT NULL,
            small_sector_warning BOOLEAN NOT NULL,
            small_sector_names_json VARCHAR NOT NULL,
            availability_hash VARCHAR NOT NULL,
            materialization_receipt_hash VARCHAR NOT NULL,
            PRIMARY KEY (
                manifest_revision, sector_revision, catalog_hash, policy_hash,
                session_date, factor_id
            )
        )
        """
    )
    connection.execute(
        "ALTER TABLE panel_factor_availability ADD COLUMN IF NOT EXISTS panel_binding_hash VARCHAR"
    )
    connection.execute(
        "ALTER TABLE panel_factor_availability "
        "ADD COLUMN IF NOT EXISTS small_sector_warning BOOLEAN DEFAULT FALSE"
    )
    connection.execute(
        "ALTER TABLE panel_factor_availability "
        "ADD COLUMN IF NOT EXISTS small_sector_names_json VARCHAR DEFAULT '[]'"
    )
    connection.execute(
        "ALTER TABLE panel_factor_availability ADD COLUMN IF NOT EXISTS availability_hash VARCHAR"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS panel_factor_availability_revision (
            revision_id VARCHAR PRIMARY KEY,
            manifest_revision VARCHAR NOT NULL,
            sector_revision VARCHAR NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            policy_hash VARCHAR NOT NULL,
            session_date DATE NOT NULL,
            factor_id VARCHAR NOT NULL,
            prior_availability_hash VARCHAR NOT NULL,
            next_availability_hash VARCHAR NOT NULL,
            materialization_receipt_hash VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    # Availability under the session cross-section identity rule: one
    # row per (cross-section, catalog, policy, session, factor), so a
    # membership change at one session leaves every earlier session's
    # availability -- and the partition it describes -- untouched. The
    # binding-keyed tables above stay as written for the snapshots
    # that recorded them; nothing writes them any more.
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS panel_cross_section_availability (
            cross_section_identity VARCHAR NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            policy_hash VARCHAR NOT NULL,
            session_date DATE NOT NULL,
            factor_id VARCHAR NOT NULL,
            universe_size INTEGER NOT NULL,
            computed_count INTEGER NOT NULL,
            coverage DOUBLE NOT NULL,
            sector_counts_json VARCHAR NOT NULL,
            winsor_lower DOUBLE,
            winsor_upper DOUBLE,
            residual_median DOUBLE,
            residual_mad DOUBLE,
            status VARCHAR NOT NULL,
            reason VARCHAR,
            panel_binding_hash VARCHAR NOT NULL,
            small_sector_warning BOOLEAN NOT NULL,
            small_sector_names_json VARCHAR NOT NULL,
            availability_hash VARCHAR NOT NULL,
            materialization_receipt_hash VARCHAR NOT NULL,
            PRIMARY KEY (
                cross_section_identity, catalog_hash, policy_hash, session_date, factor_id
            )
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS panel_cross_section_availability_revision (
            revision_id VARCHAR PRIMARY KEY,
            cross_section_identity VARCHAR NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            policy_hash VARCHAR NOT NULL,
            session_date DATE NOT NULL,
            factor_id VARCHAR NOT NULL,
            prior_availability_hash VARCHAR NOT NULL,
            next_availability_hash VARCHAR NOT NULL,
            materialization_receipt_hash VARCHAR NOT NULL,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS panel_materialization_receipt (
            receipt_hash VARCHAR PRIMARY KEY,
            market_profile_id VARCHAR NOT NULL,
            manifest_revision VARCHAR NOT NULL,
            sector_revision VARCHAR NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            spy_revision VARCHAR NOT NULL,
            policy_hash VARCHAR NOT NULL,
            panel_binding_hash VARCHAR NOT NULL,
            panel_content_hash VARCHAR NOT NULL,
            history_start DATE NOT NULL,
            as_of_session DATE NOT NULL,
            row_count BIGINT NOT NULL,
            availability_count BIGINT NOT NULL,
            admission_summary_json VARCHAR NOT NULL,
            temporal_risk_json VARCHAR NOT NULL,
            source_state_hash VARCHAR NOT NULL,
            temporal_identity_hash VARCHAR,
            knowledge_cutoff_at TIMESTAMP,
            observed_at TIMESTAMP NOT NULL
        )
        """
    )
    connection.execute(
        "ALTER TABLE panel_materialization_receipt "
        "ADD COLUMN IF NOT EXISTS temporal_identity_hash VARCHAR"
    )
    connection.execute(
        "ALTER TABLE panel_materialization_receipt "
        "ADD COLUMN IF NOT EXISTS knowledge_cutoff_at TIMESTAMP"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS active_feature_panel_binding (
            market_profile_id VARCHAR PRIMARY KEY,
            manifest_revision VARCHAR NOT NULL,
            sector_revision VARCHAR NOT NULL,
            catalog_hash VARCHAR NOT NULL,
            spy_revision VARCHAR NOT NULL,
            policy_hash VARCHAR NOT NULL,
            panel_hash VARCHAR NOT NULL,
            panel_binding_hash VARCHAR,
            panel_content_hash VARCHAR,
            history_start DATE,
            as_of_session DATE,
            materialization_receipt_hash VARCHAR,
            admission_summary_hash VARCHAR,
            temporal_risk_hash VARCHAR,
            temporal_identity_hash VARCHAR,
            source_state_hash VARCHAR,
            knowledge_cutoff_at TIMESTAMP,
            activated_at TIMESTAMP NOT NULL
        )
        """
    )
    for definition in (
        "panel_binding_hash VARCHAR",
        "panel_content_hash VARCHAR",
        "history_start DATE",
        "as_of_session DATE",
        "materialization_receipt_hash VARCHAR",
        "admission_summary_hash VARCHAR",
        "temporal_risk_hash VARCHAR",
        "temporal_identity_hash VARCHAR",
        "source_state_hash VARCHAR",
        "knowledge_cutoff_at TIMESTAMP",
    ):
        connection.execute(
            f"ALTER TABLE active_feature_panel_binding ADD COLUMN IF NOT EXISTS {definition}"
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS feature_panel_snapshot_manifest (
            snapshot_hash VARCHAR PRIMARY KEY,
            panel_binding_hash VARCHAR,
            panel_content_hash VARCHAR NOT NULL,
            manifest_uri VARCHAR NOT NULL,
            metadata_hash VARCHAR NOT NULL,
            history_start DATE NOT NULL,
            as_of_session DATE NOT NULL,
            knowledge_cutoff_at TIMESTAMP,
            temporal_identity_hash VARCHAR,
            active_listing_count INTEGER NOT NULL,
            chunk_count INTEGER NOT NULL,
            lifecycle VARCHAR NOT NULL DEFAULT 'ACTIVE',
            lifecycle_reason VARCHAR,
            lifecycle_updated_at TIMESTAMP,
            physical_availability VARCHAR NOT NULL DEFAULT 'AVAILABLE',
            eviction_plan_hash VARCHAR,
            created_at TIMESTAMP NOT NULL
        )
        """
    )
    for definition in (
        "panel_binding_hash VARCHAR",
        "knowledge_cutoff_at TIMESTAMP",
        "temporal_identity_hash VARCHAR",
        "lifecycle VARCHAR DEFAULT 'ACTIVE'",
        "lifecycle_reason VARCHAR",
        "lifecycle_updated_at TIMESTAMP",
        "physical_availability VARCHAR DEFAULT 'AVAILABLE'",
        "eviction_plan_hash VARCHAR",
    ):
        connection.execute(
            f"ALTER TABLE feature_panel_snapshot_manifest ADD COLUMN IF NOT EXISTS {definition}"
        )
    _ensure_market_journal(connection)


def declare_market_store(connection: Any) -> None:
    """Declare every table a market store may hold, as a restored one needs them: those
    `MarketDataRepository.bootstrap` makes, the version index, and three made at their first row.

    Args:
        connection: Writable connection to the store, which may be empty.
    """
    create_market_profile(connection)
    market_snapshots.install(connection)
    ensure_market_schema(connection)
    connection.execute(_SOURCE_OBSERVATION_TABLE)
    connection.execute(_WAITING_LIST_TABLE)
    declare_rebases(connection)


def market_format(connection: Any) -> str | None:
    """The format mark on a market store's profile table; None for a store with none."""
    row = storage.first(
        connection.execute(
            "SELECT comment FROM duckdb_tables() WHERE database_name = current_database()"
            " AND schema_name = 'main' AND table_name = 'market_profile'"
        )
    )
    return None if row is None or row[0] is None else str(row[0])


def market_update(store: Callable[[Any], MarketDataRepository]) -> Callable[[_Method], _Method]:
    """Run a method as one market data update of the repository ``store`` names on its instance
    (``MarketDataRepository.writing``): an update owner's loop reads its own writes from the
    workspace, and the Host publishes them into world once when the outermost update ends."""

    def wrap(method: _Method) -> _Method:
        @functools.wraps(method)
        def updating(self: Any, *args: Any, **kwargs: Any) -> Any:
            with store(self).writing():
                return method(self, *args, **kwargs)

        return cast(_Method, updating)

    return wrap


@dataclass(frozen=True)
class _BarColumns:
    """One listing's bars in an audit's window as columns: distinct sessions in order
    (``datetime64[D]``) and their closes."""

    sessions: np.ndarray
    closes: np.ndarray


def _stored_history(saved: Sequence[pa.RecordBatch]) -> AdjustedHistory:
    """A listing's stored adjusted closes, as read in batches, as one ordered history."""
    return AdjustedHistory(
        pa.chunked_array(
            [batch.column("session_date") for batch in saved], type=pa.date32()
        ).to_numpy(),
        pa.chunked_array(
            [batch.column("adjusted_close") for batch in saved], type=pa.float64()
        ).to_numpy(),
    )


def _implied_factors(
    actions: Iterable[CorporateActionEvent],
    bars: _BarColumns,
    held: Iterable[CorporateActionEvent] = (),
) -> dict[date, float]:
    """Each cash dividend's implied adjustment factor, by its ex-date: one minus its amount (a
    day's dividends together) over the raw close of the session before it, where held. A day
    whose ``held`` dividend moved has the factor from the one to the other."""
    paid: dict[date, float] = {}
    for action in actions:
        if action.action_kind == "CASH_DIVIDEND" and action.cash_amount:
            paid[action.effective_date] = paid.get(action.effective_date, 0.0) + action.cash_amount
    factors = {}
    for day, amount in paid.items():
        at = int(np.searchsorted(bars.sessions, np.datetime64(day, "D")))
        if at:
            factors[day] = 1.0 - amount / float(bars.closes[at - 1])
    for day, carried in (_implied_factors(held, bars) if held else {}).items():
        if carried != factors.get(day):
            factors[day] = factors.get(day, 1.0) / carried
    return factors


@dataclass(frozen=True)
class _ValidatedWrite:
    """One validated write's own facts beside its bars: its ingestion, rebases and actions,
    its provider attempt's listing and sessions, and its naive observation time, which dates
    its revisions, journal rows, actions and attempt."""

    ingestion_id: str
    rebases: tuple[RawBarRebase, ...]
    actions: tuple[CorporateActionEvent, ...]
    listing_id: str
    first_session: date
    last_session: date
    observed_at: datetime
    settled: date | None = None
    """The session whose stored bar this write replaces because its source settled it since."""


SETTLED_BAR: Final = "newest_bar_settled"
"""A bar revision's reason: the stored bar was its listing's newest, read before the next session
closed, and the source has settled it since. Any other correction is `provider_fact_correction`."""
PROVISIONAL: Final = "PROVISIONAL_VOLUME_ESTIMATED"
"""A provider attempt's outcome for one session whose bar was built from the session's regular
hours and its proved close, its volume estimated, since the source had not settled it."""


@dataclass(frozen=True, slots=True)
class RawMarket:
    """What the market held of some listings at one moment: their bars, their actions and the
    revision both were read at."""

    bars: Mapping[str, pa.Table]
    actions: Mapping[str, tuple[CorporateActionEvent, ...]]
    revision: str
    """The journal's count of their corrections and the newest one's time, as one identity."""


def _market_stands(connection: duckdb.DuckDBPyConnection) -> bool:
    """Whether any of the market's own tables stands; a store that holds a part of them fails at
    its first read. Asked before that read, whose failure would end a Task's transaction."""
    row = storage.first(
        connection.execute(
            "SELECT 1 FROM information_schema.tables WHERE list_contains(?, table_name) LIMIT 1",
            [list(MARKET_TABLES)],
        )
    )
    return row is not None


def holds_market(workspace: Path | WorkspaceRepository) -> bool:
    """Whether a market was ever written here. The file alone does not say so: a read may leave its
    maintenance tables in a workspace before its first data."""
    store = WorkspaceRepository(workspace) if isinstance(workspace, Path) else workspace
    if not store.path.is_file():
        return False
    with store.database.connect(read_only=True) as connection:
        return _market_stands(connection)


def awaits_first_data(store: WorkspaceRepository, own: str) -> bool:
    """Whether the tables that stand here prove a workspace before its first data: some do, and
    neither the market's nor `own`, the asker's. A file with no table at all proves nothing."""
    if not store.path.is_file():
        return False
    with store.database.connect(read_only=True) as connection:
        row = storage.first(
            connection.execute(
                "SELECT count(*) > 0 AND NOT bool_or(list_contains(?, table_name))"
                " FROM information_schema.tables WHERE table_catalog = current_database()",
                [[*MARKET_TABLES, own]],
            )
        )
    return row is not None and bool(row[0])


def market_store(repository: MarketDataRepository) -> MarketDataRepository | None:
    """The store once a market was written in it; None before."""
    return repository if holds_market(repository) else None


class MarketDataRepository(WorkspaceRepository):
    """A single-process, single-workspace owner of mutable provider observations.

    Fetching and normalization are deliberately outside this owner.  The host
    validates a bounded payload in memory, then this class performs one short
    transaction.  It supplies no multi-process coordination, automatic
    lifecycle mutation, provider arbitration, or agent-controlled SQL.
    """

    def __init__(
        self,
        workspace: Path | WorkspaceDatabase,
        *,
        cutoff_us: int | None = None,
    ) -> None:
        """Read universes from world while it serves the workspace, else its own tables."""
        super().__init__(workspace)
        self._universe_cutoff_us = cutoff_us
        self._workspace_universe = UniverseWorkspaceReader(
            self.database, open_read=lambda: self._connect(read_only=True)
        )

    def _workspace_load_universe_manifest(self, manifest_id: str) -> UniverseManifest:
        return self._workspace_universe._workspace_load_universe_manifest(manifest_id)

    def _universe_writer_workspace(self) -> str | None:
        """A stage can read this Host's committed universe while buffering its next rows."""
        if not world_reads.writes_to_world(self.path):
            return None
        return world_reads.workspace(self.path)

    def _workspace_universe_bootstrap(
        self, market_profile_id: str
    ) -> UniverseBootstrapRecord | None:
        pending = self._workspace_universe._workspace_universe_bootstrap(market_profile_id)
        if pending is not None:
            return pending
        if (workspace_id := self._universe_writer_workspace()) is not None:
            return world_tables.universe_bootstrap(
                market_profile_id, world_tables.LATEST, workspace_id=workspace_id
            )
        with self._workspace_universe_selection() as selected:
            if selected is None:
                return None
            home, catalog, log = selected
            return world_tables.universe_bootstrap(
                market_profile_id,
                self._cutoff(),
                workspace_id=home[0],
                connection=catalog,
                log=log,
                through=home[1],
            )

    @contextmanager
    def _workspace_universe_selection(
        self,
    ) -> Iterator[tuple[tuple[str, int, str], Any, sqlite3.Connection] | None]:
        if not self.path.is_file():
            yield None
            return
        with (
            self._connect(read_only=True) as connection,
            world_tables.read_universe_selection(connection) as selected,
        ):
            yield selected

    def _workspace_membership_events(self, market_profile_id: str) -> tuple[MembershipEvent, ...]:
        pending = self._workspace_universe._workspace_membership_events(market_profile_id)
        if (workspace_id := self._universe_writer_workspace()) is not None:
            settled = world_tables.membership_events(market_profile_id, workspace_id=workspace_id)
            return world_tables.merge_membership_events(settled, pending)
        with self._workspace_universe_selection() as selected:
            if selected is None:
                return pending
            home, catalog, log = selected
            settled = world_tables.membership_events(
                market_profile_id,
                self._cutoff(),
                workspace_id=home[0],
                connection=catalog,
                log=log,
                through=home[1],
            )
            return world_tables.merge_membership_events(settled, pending)

    def _cutoff(self) -> int:
        return (
            self._universe_cutoff_us
            if self._universe_cutoff_us is not None
            else int(utc_now().timestamp() * 1_000_000)
        )

    @contextmanager
    def _universe_reads(self) -> Iterator[tuple[Any, str] | None]:
        """World's universe reads while it serves the workspace (`world_reads.reading`); None,
        and the workspace's own tables answer, while it does not."""
        with world_reads.reading(self.path, with_market_tables=False) as connection:
            if connection is None:
                yield None
                return
            workspace_id = world_reads.workspace(self.path)
            if workspace_id is None:
                raise ValueError("market_data_ops.universe_workspace_unmeasured")
            yield connection, workspace_id

    @property
    def readiness(self) -> WorkspaceReadinessRepository:
        """Expose the lower-level readiness projection owner without duplicating SQL."""
        return WorkspaceReadinessRepository(self.database)

    @contextmanager
    def market_reads(
        self,
        _connection: duckdb.DuckDBPyConnection | None = None,
        *,
        cutoff_us: int = world_reads.LATEST,
        listings: Sequence[str] | None = None,
    ) -> Iterator[tuple[duckdb.DuckDBPyConnection, Mapping[str, str]]]:
        """The connection a market value read runs on, with the names of its relations (bars,
        adjusted, actions, mappings), its statements seeing one snapshot: world's as of
        `cutoff_us`, a selection's or the read's own moment, while world serves this workspace
        (``world_reads.reading``), else the workspace's own tables. A read that names its
        `listings` gets world's relations of those listings alone, filtered where they are
        scanned. A caller's connection is its own transaction, so it reads the workspace's
        tables. A research-input copy reads world only through its selection: what world held at
        the selection's cutoff, as of no later than it, whatever connection its caller holds; and
        its own tables without a selection."""
        copy = world_reads.binding(self.path) is not None
        if _connection is not None and not copy:
            yield _connection, world_reads.WORKSPACE
            return
        with world_reads.reading(self.path) as world:
            cutoff = world_reads.selected(self.path) if copy else cutoff_us
            if world is not None and cutoff is not None:
                held = cutoff if copy else None  # a copy sees what world held at its selection
                yield (
                    world,
                    world_reads.relations(
                        min(cutoff, cutoff_us),
                        held,
                        listings,
                        workspace_id=world_reads.workspace_id(self.path),
                    ),
                )
                return
        if _connection is not None:
            yield _connection, world_reads.WORKSPACE
            return
        connection = self._connect(read_only=True)
        try:
            with cast(WorkspaceConnection, connection).snapshot():
                yield connection, world_reads.WORKSPACE
        finally:
            connection.close()

    def writing(self) -> AbstractContextManager[None]:
        """One market data update of this workspace: its reads take the workspace's tables, the
        stage's buffer, and when the outermost update ends the Host publishes into world what its
        writers journaled (``world_reads.writing``, `_publish`)."""
        return world_reads.writing(self.path, self._publish)

    def _publish(self, workspace_id: str) -> dict[str, Any] | None:
        """Publish into world, as `workspace_id`'s, what this workspace's writers journaled
        (MARKET_DELTA) and world has not published, through the instance of the file this process
        holds, if it holds one, and empty the journal through what it took
        (``world.publish``); None when the journal names nothing."""
        with closing(open_workspace_database(self.path, read_only=False)) as connection:
            return world_tables.publish(self.path, connection, workspace_id)

    @market_update(lambda self: self)
    def bootstrap(self, manifest: UniverseManifest) -> None:
        """Create or upgrade market-data tables for the supplied manifest.

        Args:
            manifest: Frozen universe whose profile scopes the repository.

        """
        connection = open_workspace_database(self.path, read_only=False)
        market_snapshots.bind_market_reads(connection, self.path)

        def install() -> None:
            """Install the market and linked workspace table definitions."""
            existing = storage.first(
                connection.execute(
                    "SELECT 1 FROM duckdb_tables() WHERE database_name = current_database()"
                    " AND schema_name = 'main' AND table_name = 'market_profile'"
                )
            )
            if existing is None:
                with self.database.transaction() as schema:
                    create_market_profile(schema)
                    if world_reads.writes_to_world(self.path):
                        market_snapshots.install(schema)
            ensure_market_schema(connection)

        try:
            install_workspace_schema(
                connection,
                "market",
                install,
                tables=MARKET_TABLES,
                sequences=("market_delta_seq",),
            )
            connection.execute(
                """
                UPDATE feature_panel_snapshot_manifest
                SET physical_availability = 'AVAILABLE'
                WHERE physical_availability IS NULL
                """
            )
            connection.execute(
                """
                UPDATE feature_panel_snapshot_manifest AS snapshot
                SET panel_binding_hash = panel.panel_binding_hash
                FROM active_feature_panel_binding AS panel
                WHERE snapshot.panel_binding_hash IS NULL
                  AND snapshot.panel_content_hash = panel.panel_content_hash
                  AND snapshot.as_of_session = panel.as_of_session
                  AND snapshot.knowledge_cutoff_at = panel.knowledge_cutoff_at
                  AND snapshot.temporal_identity_hash = panel.temporal_identity_hash
                """
            )
            # When a Panel is stale is Feature's rule alone: a Feature build runs it after
            # this bootstrap and republishes the projection with it.
            profile = manifest.profile
            with storage.transaction(connection):
                touched: set[str] = set()
                selected = world_tables.selected_manifest_matches(connection, manifest)
                # Four inserts per listing became four statements per listing; a
                # 466-listing manifest issued 1,864 of them, each taking its own
                # index probe for its conflict clause. The four relations below are
                # the same rows in the same order, and each keeps its own clause.
                # `listing` resolves conflicts with DO UPDATE, so a repeated
                # listing_id must keep the last row exactly as the loop left it;
                # the DO NOTHING targets keep the first.
                identity_rows = _last_by_key(
                    [
                        (
                            listing.listing_id,
                            listing.symbol,
                            listing.mic,
                            listing.issuer_external_id,
                        )
                        for listing in manifest.listings
                    ]
                )
                mapping_rows = _first_by_key(
                    [(listing.listing_id, listing.provider_symbol) for listing in manifest.listings]
                )
                quality_at = _utc_naive(observation_time())
                quality_rows = _first_by_key(
                    [(listing.listing_id, quality_at) for listing in manifest.listings]
                )
                _membership_rows = _first_by_key(
                    [(listing.listing_id,) for listing in manifest.listings]
                )
                # A repeat bootstrap of a registered manifest writes nothing: each statement
                # below is then a no-op its conflict clause decides, about 27 ms each on a
                # full-scale store, so one read settles them all.
                registered = _manifest_registered(
                    connection,
                    manifest,
                    selected=selected,
                    identities=identity_rows,
                    members=mapping_rows,
                )
                changed = (
                    0
                    if registered
                    else storage.first(
                        connection.execute(
                            """
                INSERT INTO market_profile (
                    market_profile_id, display_name, market, currency, calendar_id, provider,
                    daily_price_basis, data_validity_class
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (market_profile_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    provider = excluded.provider,
                    daily_price_basis = excluded.daily_price_basis,
                    data_validity_class = excluded.data_validity_class
                WHERE ROW(
                    market_profile.display_name, market_profile.provider,
                    market_profile.daily_price_basis, market_profile.data_validity_class
                ) IS DISTINCT FROM ROW(
                    excluded.display_name, excluded.provider,
                    excluded.daily_price_basis, excluded.data_validity_class
                )
                """,
                            [
                                profile.market_profile_id,
                                profile.display_name,
                                profile.market,
                                profile.currency,
                                profile.calendar_id,
                                profile.provider,
                                profile.daily_price_basis,
                                profile.data_validity_class,
                            ],
                        )
                    )[0]
                )
                changed += (
                    0
                    if selected or registered
                    else storage.first(
                        connection.execute(
                            """
                INSERT INTO universe_manifest (
                    manifest_id, market_profile_id, as_of_date, revision_sha256,
                    data_validity_class, listing_count, universe_membership_basis,
                    is_point_in_time_historical, membership_fingerprint,
                    qualification_policy_hash, universe_policy_type,
                    universe_components_json, survivorship_bias_warning,
                    research_use_class, qualification_obligations_json, membership_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (manifest_id) DO UPDATE SET
                    as_of_date = excluded.as_of_date,
                    revision_sha256 = excluded.revision_sha256,
                    listing_count = excluded.listing_count,
                    universe_membership_basis = excluded.universe_membership_basis,
                    is_point_in_time_historical = excluded.is_point_in_time_historical,
                    membership_fingerprint = excluded.membership_fingerprint,
                    qualification_policy_hash = excluded.qualification_policy_hash,
                    universe_policy_type = excluded.universe_policy_type,
                    universe_components_json = excluded.universe_components_json,
                    survivorship_bias_warning = excluded.survivorship_bias_warning,
                    research_use_class = excluded.research_use_class,
                    qualification_obligations_json = excluded.qualification_obligations_json,
                    membership_sha256 = excluded.membership_sha256
                WHERE ROW(
                    universe_manifest.as_of_date, universe_manifest.revision_sha256,
                    universe_manifest.listing_count, universe_manifest.universe_membership_basis,
                    universe_manifest.is_point_in_time_historical,
                    universe_manifest.membership_fingerprint,
                    universe_manifest.qualification_policy_hash,
                    universe_manifest.universe_policy_type,
                    universe_manifest.universe_components_json,
                    universe_manifest.survivorship_bias_warning,
                    universe_manifest.research_use_class,
                    universe_manifest.qualification_obligations_json,
                    universe_manifest.membership_sha256
                ) IS DISTINCT FROM ROW(
                    excluded.as_of_date, excluded.revision_sha256, excluded.listing_count,
                    excluded.universe_membership_basis, excluded.is_point_in_time_historical,
                    excluded.membership_fingerprint, excluded.qualification_policy_hash,
                    excluded.universe_policy_type, excluded.universe_components_json,
                    excluded.survivorship_bias_warning, excluded.research_use_class,
                    excluded.qualification_obligations_json, excluded.membership_sha256
                )
                """,
                            manifest_values(manifest),
                        )
                    )[0]
                )
                if identity_rows and not registered:
                    with _staged_rows(
                        connection,
                        "listing_identity_stage",
                        {
                            "listing_id": pa.array([str(row[0]) for row in identity_rows]),
                            "display_symbol": pa.array([str(row[1]) for row in identity_rows]),
                            "mic": pa.array([str(row[2]) for row in identity_rows]),
                            "issuer_external_id": pa.array(
                                [None if row[3] is None else str(row[3]) for row in identity_rows]
                            ),
                        },
                    ) as stage:
                        touched.update(
                            (listing_id, None, None)
                            for listing_id in connection.execute(
                                f"""
                            INSERT INTO listing
                            SELECT listing_id, ?, display_symbol, mic, issuer_external_id
                            FROM {stage}
                            ON CONFLICT (listing_id) DO UPDATE SET
                                display_symbol = excluded.display_symbol,
                                mic = excluded.mic,
                                issuer_external_id = excluded.issuer_external_id
                            WHERE ROW(
                                listing.display_symbol, listing.mic, listing.issuer_external_id
                            ) IS DISTINCT FROM ROW(
                                excluded.display_symbol, excluded.mic, excluded.issuer_external_id
                            )
                            RETURNING listing_id
                            """,
                                [profile.market_profile_id],
                            ).fetchnumpy()["listing_id"]
                        )
                    with _staged_rows(
                        connection,
                        "provider_mapping_stage",
                        {
                            "listing_id": pa.array([str(row[0]) for row in mapping_rows]),
                            "provider_symbol": pa.array([str(row[1]) for row in mapping_rows]),
                        },
                    ) as stage:
                        target = market_snapshots.pending_table(
                            self.path, "provider_symbol_mapping"
                        )
                        touched.update(
                            (listing_id, profile.provider, profile.manifest_as_of)
                            for listing_id in connection.execute(
                                f"""
                            INSERT INTO {target}
                            SELECT fresh.listing_id, fresh.provider, fresh.provider_symbol,
                                   fresh.effective_from, NULL, 'ACTIVE'
                            FROM (
                                SELECT listing_id, $provider AS provider, provider_symbol,
                                       $as_of::DATE AS effective_from FROM {stage}
                            ) fresh
                            ANTI JOIN provider_symbol_mapping USING (
                                listing_id, provider, effective_from
                            )
                            ANTI JOIN ({_STANDING_MAPPINGS}) standing USING (
                                listing_id, provider_symbol
                            )
                            ON CONFLICT (listing_id, provider, effective_from) DO NOTHING
                            RETURNING listing_id
                            """,
                                {"provider": profile.provider, "as_of": profile.manifest_as_of},
                            ).fetchnumpy()["listing_id"]
                        )
                    with _staged_rows(
                        connection,
                        "data_quality_stage",
                        {
                            "listing_id": pa.array([str(row[0]) for row in quality_rows]),
                            "observed_at": pa.array(
                                [row[1] for row in quality_rows], pa.timestamp("us")
                            ),
                        },
                    ) as stage:
                        connection.execute(
                            f"""
                        INSERT INTO data_quality
                        SELECT listing_id, NULL, 'DATA_UNREADY', 'no validated bar yet',
                               observed_at
                        FROM {stage}
                        ON CONFLICT (listing_id) DO NOTHING
                        """
                        )
                    with _staged_rows(
                        connection,
                        "manifest_listing_stage",
                        {
                            "listing_id": pa.array(
                                [] if selected else [str(row[0]) for row in _membership_rows],
                                type=pa.string(),
                            )
                        },
                    ) as stage:
                        changed += storage.first(
                            connection.execute(
                                f"""
                        INSERT INTO universe_manifest_listing
                        SELECT ?, listing_id FROM {stage}
                        ON CONFLICT (manifest_id, listing_id) DO NOTHING
                        """,
                                [manifest.manifest_id],
                            )
                        )[0]
                # The reference rows become known at this write, after the Task's admission.
                reference_at = utc_now()
                if touched:
                    record_scope(
                        connection,
                        "reference",
                        profile.market_profile_id,
                        reference_at,
                        sorted(touched, key=str),
                    )
                if changed:
                    record_scope(connection, "reference", profile.market_profile_id, reference_at)
            self.readiness.reconcile_incomplete_panel_identity(
                connection,
                market_profile_id=profile.market_profile_id,
                observed_at=reference_at,
            )
            checkpoint_workspace_database(connection)
        finally:
            connection.close()

    def load_universe_manifest(self, manifest_id: str) -> UniverseManifest:
        """Read a frozen manifest from world, or from the rollback workspace."""
        with self._universe_reads() as source:
            if source is not None:
                connection, workspace_id = source
                return world_tables.load_universe_manifest(
                    manifest_id, self._cutoff(), workspace_id=workspace_id, connection=connection
                )
        return self._workspace_load_universe_manifest(manifest_id)

    @market_update(lambda self: self)
    def record_universe_bootstrap(self, record: UniverseBootstrapRecord) -> None:
        """Freeze T0 and U0 once; a second, different record for the profile is refused."""
        existing = self._workspace_universe_bootstrap(record.market_profile_id)
        if existing is not None:
            if existing.record_hash != record.record_hash:
                raise ValueError("universe bootstrap is already recorded with another identity")
            return
        connection = self._connect()
        try:
            with storage.transaction(connection):
                written = storage.first(
                    connection.execute(
                        """
                INSERT INTO universe_bootstrap VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (market_profile_id) DO NOTHING
                """,
                        bootstrap_values(record),
                    )
                )[0]
                if written:
                    record_scope(connection, "universe", record.market_profile_id, utc_now())
        finally:
            connection.close()

    def universe_bootstrap(self, market_profile_id: str) -> UniverseBootstrapRecord | None:
        """Return the profile's frozen bootstrap boundary, at the selected cutoff."""
        with self._universe_reads() as source:
            if source is not None:
                connection, workspace_id = source
                return world_tables.universe_bootstrap(
                    market_profile_id,
                    self._cutoff(),
                    workspace_id=workspace_id,
                    connection=connection,
                )
        return self._workspace_universe_bootstrap(market_profile_id)

    def record_universe_source_observation(self, observation: UniverseSourceObservation) -> None:
        """Idempotently record a bounded explicit source check, upgrading only this owned table."""
        expected_session = membership_effective_session(
            observed_at=observation.observed_at,
            decided_at=observation.observed_at,
            not_before=observation.observed_at.date() - timedelta(days=2),
        )
        if observation.first_eligible_session != expected_session:
            raise ValueError("universe_membership.observation_session_mismatch")
        values = (
            observation.observation_hash,
            observation.market_profile_id,
            _utc_naive(observation.observed_at),
            _utc_naive(observation.previous_observed_at)
            if observation.previous_observed_at is not None
            else None,
            observation.candidate_membership_hash,
            observation.source_identity_hash,
            observation.first_eligible_session,
        )
        connection = self._connect()
        try:
            connection.execute(_SOURCE_OBSERVATION_TABLE)
            stored = storage.first(
                connection.execute(
                    "INSERT INTO universe_source_observation VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (observation_hash) DO NOTHING RETURNING *",
                    values,
                )
            )
            if stored is None:
                stored = storage.first(
                    connection.execute(
                        "SELECT * FROM universe_source_observation WHERE observation_hash = ?",
                        [observation.observation_hash],
                    )
                )
            if stored != values:
                raise ValueError("universe_membership.observation_conflict")
        finally:
            connection.close()

    def keep_waiting_list(
        self, market_profile_id: str, waiting: WaitingUniverseList | None
    ) -> None:
        """Keep the list that waits in place of an earlier one; None keeps none."""
        connection = self._connect()
        try:
            connection.execute(_WAITING_LIST_TABLE)
            if waiting is None:
                connection.execute(
                    "DELETE FROM universe_waiting_list WHERE market_profile_id = ?",
                    [market_profile_id],
                )
                return
            connection.execute(
                "INSERT OR REPLACE INTO universe_waiting_list VALUES (?, ?, ?, ?)",
                [
                    market_profile_id,
                    json.dumps(waiting.document, sort_keys=True, separators=(",", ":")),
                    json.dumps([day.isoformat() for day in waiting.read_on]),
                    waiting.settled,
                ],
            )
        finally:
            connection.close()

    def waiting_list(self, market_profile_id: str) -> WaitingUniverseList | None:
        """The list that waits, if one does; an older workspace has none."""
        if not self.path.exists():
            return None
        connection = self._connect(read_only=True)
        try:
            if not _table_exists(connection, "universe_waiting_list"):
                return None
            row = storage.first(
                connection.execute(
                    "SELECT candidate_manifest_json, read_on_json, settled "
                    "FROM universe_waiting_list WHERE market_profile_id = ?",
                    [market_profile_id],
                )
            )
        finally:
            connection.close()
        if row is None:
            return None
        return WaitingUniverseList(
            document=json.loads(str(row[0])),
            read_on=tuple(date.fromisoformat(day) for day in json.loads(str(row[1]))),
            settled=bool(row[2]),
        )

    def leaving_listings(self, manifest_revision: str) -> frozenset[str]:
        """The listings of a manifest that the list that waits no longer names; none where no list
        waits."""
        if not self.path.exists():
            return frozenset()
        manifest = self.load_universe_manifest_revision(manifest_revision)
        waiting = self.waiting_list(manifest.profile.market_profile_id)
        if waiting is None:
            return frozenset()
        document: Any = waiting.document
        stays = {one["symbol"] for one in document["candidates"]}
        return frozenset(one.listing_id for one in manifest.listings if one.symbol not in stays)

    def universe_source_observations(
        self, market_profile_id: str, *, limit: int = 20
    ) -> tuple[UniverseSourceObservation, ...]:
        """Read recent checks without requiring a writer migration of an older workspace."""
        if limit < 1:
            raise ValueError("universe_membership.observation_limit_invalid")
        if not self.path.exists():
            return ()
        connection = self._connect(read_only=True)
        try:
            if not _table_exists(connection, "universe_source_observation"):
                return ()
            with (
                closing(
                    connection.sql(
                        "SELECT observation_hash, observed_at, previous_observed_at, "
                        "candidate_membership_hash, source_identity_hash, first_eligible_session "
                        "FROM universe_source_observation WHERE market_profile_id = ? "
                        "ORDER BY observed_at DESC, observation_hash LIMIT ?",
                        params=[market_profile_id, limit],
                    )
                ) as relation,
                relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
            ):
                return tuple(
                    _read_market_records(
                        reader,
                        lambda row: UniverseSourceObservation(
                            observation_hash=str(row[0]),
                            market_profile_id=market_profile_id,
                            observed_at=_utc_aware(row[1]),
                            previous_observed_at=_utc_aware(row[2]) if row[2] is not None else None,
                            candidate_membership_hash=str(row[3]),
                            source_identity_hash=str(row[4]),
                            first_eligible_session=row[5],
                        ),
                    )
                )
        finally:
            connection.close()

    @market_update(lambda self: self)
    def append_membership_events(self, events: Sequence[MembershipEvent]) -> None:
        """Append membership events in journal order; a gap or a rewrite is refused."""
        if not events:
            return
        profiles = {item.market_profile_id for item in events}
        if len(profiles) != 1:
            raise ValueError("membership events must belong to one market profile")
        profile = profiles.pop()
        bootstrap = self._workspace_universe_bootstrap(profile)
        if bootstrap is None:
            raise ValueError("membership events require a recorded universe bootstrap")
        ordered = sorted(events, key=lambda item: item.sequence)
        for event in ordered:
            if (
                membership_effective_session(
                    observed_at=event.observed_at,
                    decided_at=event.decided_at,
                    not_before=event.effective_session,
                )
                != event.effective_session
            ):
                raise ValueError("universe_membership.effective_session_precedes_knowledge")
        connection = self._connect()
        try:
            with storage.transaction(connection):
                last = storage.first(
                    connection.execute(
                        """
                SELECT max(sequence), max(effective_session)
                FROM universe_membership_event WHERE market_profile_id = ?
                """,
                        [profile],
                    )
                )
                if last is not None and last[0] is not None:
                    next_sequence = int(last[0]) + 1
                    latest_effective = last[1]
                else:
                    workspace_id = self._universe_writer_workspace()
                    settled = (
                        world_tables.membership_events(profile, workspace_id=workspace_id)
                        if workspace_id is not None
                        else ()
                    )
                    next_sequence = settled[-1].sequence + 1 if settled else 1
                    latest_effective = (
                        settled[-1].effective_session if settled else bootstrap.t0_session
                    )
                for event in ordered:  # every event is judged before any is written
                    if event.sequence != next_sequence:
                        raise ValueError("membership event sequence is not the journal's next")
                    if event.effective_session < bootstrap.t0_session:
                        raise ValueError(
                            "membership event takes effect before the bootstrap session"
                        )
                    # Event ordering is separate from source-observation freshness;
                    # unchanged checks live in universe_source_observation.
                    if event.effective_session < latest_effective:
                        raise ValueError(
                            "membership event takes effect before the journal's latest"
                        )
                    latest_effective = event.effective_session
                    next_sequence += 1
                with _staged_rows(
                    connection, "appended_membership_events", _membership_rows(ordered)
                ) as staged:
                    connection.execute(f"INSERT INTO universe_membership_event FROM {staged}")
                record_scope(connection, "universe", profile, utc_now())
        finally:
            connection.close()

    def membership_events(self, market_profile_id: str) -> tuple[MembershipEvent, ...]:
        """Return the profile's membership journal at the selected cutoff."""
        with self._universe_reads() as source:
            if source is not None:
                connection, workspace_id = source
                return world_tables.membership_events(
                    market_profile_id,
                    self._cutoff(),
                    workspace_id=workspace_id,
                    connection=connection,
                )
        return self._workspace_membership_events(market_profile_id)

    def research_listing_sources(self, manifest: UniverseManifest) -> dict[str, str]:
        """Coverage and its admitting source, not current/session eligibility.

        Keep the initial cohort and each journal entry for historical samples,
        lookbacks and exited holdings. Current mappings take precedence; prior
        names retain their last entry's source. No per-day copy or array scan.
        """
        bootstrap = self.universe_bootstrap(manifest.profile.market_profile_id)
        sources = (
            dict.fromkeys(bootstrap.cohort_listing_ids, bootstrap.manifest_revision)
            if bootstrap is not None
            else {}
        )
        if bootstrap is not None:
            events = self.membership_events(manifest.profile.market_profile_id)
            for event in standing_events(events):
                if event.kind == "ENTRY":
                    sources[event.listing_id] = event.manifest_revision
        sources.update((item.listing_id, manifest.revision_sha256) for item in manifest.listings)
        return sources

    def membership_schedule(
        self,
        market_profile_id: str,
        *,
        sessions: Sequence[date],
        fallback_listing_ids: Sequence[str],
    ) -> MembershipSchedule:
        """Per-session membership over ``sessions``, replayed from the journal.

        Before the bootstrap is recorded every session holds
        ``fallback_listing_ids`` -- the manifest whose cohort is being built.
        """
        with self._universe_reads() as source:
            if source is not None:
                connection, workspace_id = source
                return world_tables.membership_schedule(
                    market_profile_id,
                    sessions,
                    fallback_listing_ids,
                    self._cutoff(),
                    workspace_id=workspace_id,
                    connection=connection,
                )
        return resolve_membership_schedule(
            sessions=sessions,
            bootstrap=self.universe_bootstrap(market_profile_id),
            events=self.membership_events(market_profile_id),
            fallback_listing_ids=fallback_listing_ids,
        )

    def load_universe_manifest_revision(self, manifest_revision: str) -> UniverseManifest:
        """Restore one unambiguous manifest from its immutable content revision."""
        with self._universe_reads() as source:
            if source is not None:
                connection, workspace_id = source
                return world_tables.load_universe_manifest_revision(
                    manifest_revision,
                    self._cutoff(),
                    workspace_id=workspace_id,
                    connection=connection,
                )
        with self._connect(read_only=True) as connection:
            selected = storage.first(
                connection.execute(
                    """
                    SELECT min(manifest_id) FROM (
                        SELECT manifest_id FROM universe_manifest
                        WHERE revision_sha256 = ? LIMIT 2
                    ) HAVING count(*) = 1
                    """,
                    [manifest_revision],
                )
            )
            if selected is None:
                raise ValueError("workspace manifest revision is missing or ambiguous")
        return self.load_universe_manifest(str(selected[0]))

    @staticmethod
    def _source_admission_identity(
        connection: duckdb.DuckDBPyConnection, market_profile_id: str
    ) -> tuple[str, str] | None:
        if not _market_stands(connection):
            return None
        onboarding = storage.first(
            connection.execute(
                """SELECT research_manifest_id, research_manifest_revision
               FROM current_universe_onboarding
               WHERE lifecycle = 'COMPLETED' AND research_manifest_id IS NOT NULL
                 AND acquisition_manifest_id LIKE ?
               ORDER BY updated_at DESC LIMIT 1""",
                [f"{market_profile_id}:acquisition:%"],
            )
        )
        if onboarding is None:
            return None
        activated = storage.first(
            connection.execute(
                """SELECT u.manifest_id, u.revision_sha256
               FROM manifest_transition t
               JOIN universe_manifest u ON u.revision_sha256 = t.next_manifest_revision
               JOIN workspace_readiness r ON r.market_profile_id = t.market_profile_id
                 AND r.active_membership_fingerprint = t.membership_fingerprint
               WHERE t.market_profile_id = ?
                 AND t.lifecycle IN ('ACTIVATED', 'SOURCE_CHANGED_ACTIVE_SET_UNCHANGED')
               ORDER BY t.activated_at DESC, t.created_at DESC LIMIT 1""",
                [market_profile_id],
            )
        )
        chosen = activated or onboarding
        return str(chosen[0]), str(chosen[1])

    def source_admission_manifest(self, *, market_profile_id: str) -> UniverseManifest | None:
        """Return the admitted source root before Feature-only subsets."""
        if not self.path.exists():
            return None
        with self._connect(read_only=True) as connection:
            root = self._source_admission_identity(connection, market_profile_id)
        if root is None:
            return None
        manifest = self.load_universe_manifest(root[0])
        if (
            manifest.revision_sha256 != root[1]
            or manifest.profile.market_profile_id != market_profile_id
        ):
            raise ValueError("source admission manifest binding has drifted")
        return manifest

    def current_quality_filtered_research_manifest(
        self,
        *,
        market_profile_id: str,
    ) -> UniverseManifest | None:
        """Return the latest host-admitted research manifest for Front Desk admission.

        An activated source transition owns the nominal candidate roster. Raw
        requalification may omit an existing member that still belongs to the
        observed source; that omission is usability, not a membership exit.
        Feature admissions refine the activated root. An approved addition to the same
        candidate roster preserves the prior raw root's qualified Panel for recovery.
        Legacy onboarding-only workspaces retain their original admission root.
        """
        if not self.path.exists():
            return None
        connection = self._connect(read_only=True)
        try:
            root_row = self._source_admission_identity(connection, market_profile_id)
            if root_row is None:
                return None
            admissions = connection.execute(
                """
                SELECT candidate_manifest_revision, research_manifest_id,
                       research_manifest_revision, created_at, admission_hash
                FROM feature_input_admission
                UNION ALL
                SELECT t.next_manifest_revision, u.manifest_id, t.prior_manifest_revision,
                       t.created_at, t.transition_id
                FROM manifest_transition t
                JOIN workspace_readiness r USING (market_profile_id)
                JOIN universe_manifest u ON u.revision_sha256 = t.prior_manifest_revision
                WHERE t.market_profile_id = ? AND t.lifecycle = 'ACTIVATED'
                  AND t.membership_fingerprint = r.active_membership_fingerprint
                  AND t.approved_at IS NOT NULL AND t.removals_json = '[]'
                  AND t.additions_json <> '[]'
                  AND t.next_manifest_revision <> t.prior_manifest_revision
                ORDER BY created_at DESC, admission_hash DESC
                """,
                [market_profile_id],
            ).fetchnumpy()
            readiness_row = storage.first(
                connection.execute(
                    """
                SELECT active_manifest_id, active_manifest_revision
                FROM workspace_readiness
                WHERE market_profile_id = ?
                """,
                    [market_profile_id],
                )
            )
        finally:
            connection.close()

        root_id, root_revision = str(root_row[0]), str(root_row[1])
        edges_by_parent: dict[str, list[tuple[str, str]]] = {}
        for parent, child, revision in zip(
            admissions["candidate_manifest_revision"],
            admissions["research_manifest_id"],
            admissions["research_manifest_revision"],
            strict=True,
        ):
            edges_by_parent.setdefault(str(parent), []).append((str(child), str(revision)))

        if readiness_row is not None and readiness_row[0] is not None:
            selected = (str(readiness_row[0]), str(readiness_row[1]))
            reachable = {root_revision}
            pending = [root_revision]
            manifest_ids = {root_revision: root_id}
            while pending:
                parent_revision = pending.pop()
                for child_id, child_revision in edges_by_parent.get(parent_revision, ()):
                    known_id = manifest_ids.get(child_revision)
                    if known_id is not None and known_id != child_id:
                        raise ValueError(
                            "feature-input admission lineage has conflicting identities"
                        )
                    manifest_ids[child_revision] = child_id
                    if child_revision not in reachable:
                        reachable.add(child_revision)
                        pending.append(child_revision)
            if selected[1] not in reachable or manifest_ids.get(selected[1]) != selected[0]:
                raise ValueError("workspace readiness active manifest is outside admission lineage")
        else:
            # Legacy/onboarding-only workspaces do not yet have an active
            # readiness pointer. Follow the latest durable admission at each
            # parent until the stable terminal membership is reached.
            selected = (root_id, root_revision)
            visited: set[str] = set()
            while selected[1] not in visited:
                visited.add(selected[1])
                children = edges_by_parent.get(selected[1], ())
                if not children:
                    break
                child = children[0]
                if child[1] == selected[1]:
                    if child[0] != selected[0]:
                        raise ValueError(
                            "feature-input admission self-edge changed manifest identity"
                        )
                    break
                selected = child

        manifest = self.load_universe_manifest(str(selected[0]))
        if manifest.revision_sha256 != str(selected[1]):
            raise ValueError("quality-filtered research manifest binding has drifted")
        root = self.load_universe_manifest(root_id)
        if manifest.profile.market_profile_id != market_profile_id or not {
            item.listing_id for item in manifest.listings
        }.issubset({item.listing_id for item in root.listings}):
            raise ValueError("quality-filtered research manifest escaped onboarding authority")
        return manifest

    def record_manifest_transition(
        self,
        *,
        transition_id: str,
        market_profile_id: str,
        prior_manifest_revision: str | None,
        membership_fingerprint: str,
        additions: Sequence[str],
        removals: Sequence[str],
        lifecycle: str,
        approved_at: datetime | None,
        created_at: datetime,
        renamed: Sequence[tuple[str, str]] = (),
        approved_by: Mapping[str, object] | None = None,
    ) -> ManifestTransitionRecord:
        """Persist a proposed manifest transition and return its durable record.

        Args:
            transition_id: Stable identifier for the proposal.
            market_profile_id: Market scope of the proposed transition.
            prior_manifest_revision: Revision being replaced, if any.
            membership_fingerprint: Identity of the proposed member set.
            additions: Listing identities entering the member set.
            removals: Listing identities leaving the member set.
            lifecycle: Initial transition state.
            approved_at: Approval instant, if already approved.
            created_at: Proposal creation instant.
            renamed: Each company that only changed its ticker, by its old and its new one.
            approved_by: Who approved it, if already approved.

        Returns:
            The persisted transition record.

        """
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO manifest_transition (
                    transition_id, market_profile_id, prior_manifest_revision,
                    membership_fingerprint, additions_json, removals_json, lifecycle, approved_at,
                    created_at, renamed_json, approved_by_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (transition_id) DO NOTHING
                """,
                [
                    transition_id,
                    market_profile_id,
                    prior_manifest_revision,
                    membership_fingerprint,
                    json.dumps(tuple(sorted(additions)), separators=(",", ":")),
                    json.dumps(tuple(sorted(removals)), separators=(",", ":")),
                    lifecycle,
                    _utc_naive(approved_at) if approved_at is not None else None,
                    _utc_naive(created_at),
                    json.dumps(renamed) if renamed else None,
                    json.dumps(approved_by, sort_keys=True) if approved_by else None,
                ],
            )
        finally:
            connection.close()
        return self.manifest_transition(transition_id)

    def manifest_transition(self, transition_id: str) -> ManifestTransitionRecord:
        """Load one manifest transition by its durable identifier.

        Raises:
            ValueError: The transition is missing or its members are invalid.

        """
        connection = self._connect(read_only=True)
        try:
            # A workspace no writer of this release has opened keeps neither later column.
            columns = {name for _, name, *_ in table_info(connection, "manifest_transition")}
            renamed, approved_by = (
                column if column in columns else "NULL"
                for column in ("renamed_json", "approved_by_json")
            )
            row = storage.first(
                connection.execute(
                    f"""
                SELECT transition_id, market_profile_id, prior_manifest_revision,
                       next_manifest_revision, membership_fingerprint, additions_json,
                       removals_json, lifecycle, approved_at, activated_at, created_at,
                       {renamed}, {approved_by}
                FROM manifest_transition WHERE transition_id = ?
                """,
                    [transition_id],
                )
            )
        finally:
            connection.close()
        if row is None:
            raise ValueError("manifest transition does not exist")
        additions = json.loads(str(row[5]))
        removals = json.loads(str(row[6]))
        if not isinstance(additions, list) or not isinstance(removals, list):
            raise ValueError("manifest transition members are invalid")
        return ManifestTransitionRecord(
            transition_id=str(row[0]),
            market_profile_id=str(row[1]),
            prior_manifest_revision=str(row[2]) if row[2] is not None else None,
            next_manifest_revision=str(row[3]) if row[3] is not None else None,
            membership_fingerprint=str(row[4]),
            additions=tuple(str(item) for item in additions),
            removals=tuple(str(item) for item in removals),
            lifecycle=str(row[7]),
            approved_at=row[8],
            activated_at=row[9],
            created_at=row[10],
            renamed=tuple((old, new) for old, new in json.loads(row[11] or "[]")),
            approved_by=None if row[12] is None else json.loads(row[12]),
        )

    def renamed_in(self, transition_id: str) -> tuple[tuple[str, str], ...]:
        """Each company a proposed transition only renames; none where it was never recorded, as
        one proposed on a manifest replaced since."""
        try:
            return self.manifest_transition(transition_id).renamed
        except ValueError as exc:
            if str(exc) != "manifest transition does not exist":
                raise
            return ()

    def approve_manifest_transition(
        self, transition_id: str, *, approved_at: datetime, approved_by: Mapping[str, object]
    ) -> None:
        """Mark a proposed transition approved for onboarding, and by whom.

        Raises:
            ValueError: The transition cannot be approved in its current state.

        """
        connection = self._connect()
        try:
            result = connection.execute(
                """
                UPDATE manifest_transition
                SET lifecycle = 'ONBOARDING_IN_PROGRESS', approved_at = ?, approved_by_json = ?
                WHERE transition_id = ? AND lifecycle IN ('PROPOSED', 'ONBOARDING_IN_PROGRESS')
                """,
                [
                    _utc_naive(approved_at),
                    json.dumps(approved_by, sort_keys=True),
                    transition_id,
                ],
            )
            if result.rowcount == 0:
                raise ValueError("manifest transition cannot be approved")
        finally:
            connection.close()

    def activate_workspace_manifest(
        self,
        *,
        transition_id: str,
        manifest: UniverseManifest,
        membership_fingerprint: str,
        candidate_manifest_document: Mapping[str, object],
        checked_at: datetime,
        changed_at: datetime,
        within_activation: ActivationStep,
    ) -> WorkspaceReadinessRecord:
        """Atomically promote a completed manifest without rewriting history.

        ``within_activation`` is the caller's step, run inside this transaction: the state it
        writes belongs to another owner, which defines it, so activation stays atomic.
        """
        self.bootstrap(manifest)
        candidate_json = json.dumps(
            candidate_manifest_document, sort_keys=True, separators=(",", ":")
        )
        connection = self._connect()
        try:
            with storage.transaction(connection):
                transition = storage.first(
                    connection.execute(
                        """
                SELECT lifecycle, prior_manifest_revision
                FROM manifest_transition WHERE transition_id = ?
                """,
                        [transition_id],
                    )
                )
                if transition is None:
                    raise ValueError("manifest transition does not exist")
                if str(transition[0]) != "ONBOARDING_IN_PROGRESS":
                    raise ValueError("manifest transition is not ready for activation")
                connection.execute(
                    """
                UPDATE manifest_transition
                SET next_manifest_revision = ?, lifecycle = 'ACTIVATED', activated_at = ?
                WHERE transition_id = ?
                """,
                    [manifest.revision_sha256, _utc_naive(changed_at), transition_id],
                )
                within_activation(
                    connection,
                    transition_id=transition_id,
                    prior_manifest_revision=None if transition[1] is None else str(transition[1]),
                    next_manifest_revision=manifest.revision_sha256,
                    at=changed_at,
                )
                WorkspaceReadinessRepository.feature_building_for_manifest(
                    connection,
                    market_profile_id=manifest.profile.market_profile_id,
                    manifest_id=manifest.manifest_id,
                    manifest_revision=manifest.revision_sha256,
                    membership_fingerprint=membership_fingerprint,
                    candidate_manifest_json=candidate_json,
                    checked_at=checked_at,
                    changed_at=changed_at,
                )
        finally:
            connection.close()
        record = self.readiness.load(manifest.profile.market_profile_id)
        if record is None:
            raise AssertionError("activated workspace manifest is missing")
        return record

    def record_source_change_without_active_set_change(
        self,
        *,
        transition_id: str,
        active_manifest: UniverseManifest,
        membership_fingerprint: str,
        candidate_manifest_document: Mapping[str, object],
        checked_at: datetime,
        changed_at: datetime,
    ) -> WorkspaceReadinessRecord:
        """Advance source provenance without manufacturing a Panel revision."""
        candidate_json = json.dumps(
            candidate_manifest_document, sort_keys=True, separators=(",", ":")
        )
        connection = self._connect()
        try:
            with storage.transaction(connection):
                transition = storage.first(
                    connection.execute(
                        "SELECT lifecycle, prior_manifest_revision FROM manifest_transition "
                        "WHERE transition_id = ?",
                        [transition_id],
                    )
                )
                if transition is None or str(transition[0]) != "ONBOARDING_IN_PROGRESS":
                    raise ValueError("manifest transition is not ready for source-only activation")
                if str(transition[1]) != active_manifest.revision_sha256:
                    raise ValueError("source-only transition differs from the active manifest")
                connection.execute(
                    """
                UPDATE manifest_transition
                SET next_manifest_revision = ?,
                    lifecycle = 'SOURCE_CHANGED_ACTIVE_SET_UNCHANGED', activated_at = ?
                WHERE transition_id = ?
                """,
                    [active_manifest.revision_sha256, _utc_naive(changed_at), transition_id],
                )
                WorkspaceReadinessRepository.feature_building_for_source_change(
                    connection,
                    market_profile_id=active_manifest.profile.market_profile_id,
                    manifest_revision=active_manifest.revision_sha256,
                    membership_fingerprint=membership_fingerprint,
                    candidate_manifest_json=candidate_json,
                    checked_at=checked_at,
                    changed_at=changed_at,
                )
        finally:
            connection.close()
        record = self.readiness.load(active_manifest.profile.market_profile_id)
        if record is None:
            raise ValueError("source-only readiness activation was not durable")
        return record

    def admit_current_universe_onboarding(
        self,
        manifest: UniverseManifest,
        *,
        onboarding_id: str,
        candidate_manifest_hash: str,
        candidate_manifest_document: Mapping[str, object],
        history_start: date,
        as_of_session: date,
        calendar_by_listing_id: Mapping[str, str],
        observed_at: datetime,
        requested_listing_ids: tuple[str, ...] = (),
    ) -> CurrentUniverseOnboardingRun:
        """Persist a resumable full-universe onboarding intent and its units of work."""
        if history_start > as_of_session:
            raise ValueError("onboarding history start is after as_of session")
        known_listing_ids = {listing.listing_id for listing in manifest.listings}
        selected_ids = set(requested_listing_ids) if requested_listing_ids else known_listing_ids
        if selected_ids - known_listing_ids or set(calendar_by_listing_id) != selected_ids:
            raise ValueError("onboarding calendar scope does not match acquisition manifest")
        if any(calendar not in {"XNYS", "XNAS"} for calendar in calendar_by_listing_id.values()):
            raise ValueError("onboarding has an unsupported listing calendar")
        self.bootstrap(manifest)
        observed = _utc_naive(observed_at)
        document_json = json.dumps(
            candidate_manifest_document,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        connection = self._connect()
        try:
            with storage.transaction(connection):
                existing = storage.first(
                    connection.execute(
                        """
                SELECT candidate_manifest_hash, acquisition_manifest_id,
                       acquisition_manifest_revision, history_start, as_of_session
                FROM current_universe_onboarding WHERE onboarding_id = ?
                """,
                        [onboarding_id],
                    )
                )
                expected = (
                    candidate_manifest_hash,
                    manifest.manifest_id,
                    manifest.revision_sha256,
                    history_start,
                    as_of_session,
                )
                if existing is None:
                    connection.execute(
                        """
                    INSERT INTO current_universe_onboarding (
                        onboarding_id, candidate_manifest_hash, candidate_manifest_json,
                        acquisition_manifest_id, acquisition_manifest_revision, history_start,
                        as_of_session, lifecycle, quality_admission_hash, research_manifest_id,
                        research_manifest_revision, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'RUNNING', NULL, NULL, NULL, ?, ?)
                    """,
                        [
                            onboarding_id,
                            candidate_manifest_hash,
                            document_json,
                            manifest.manifest_id,
                            manifest.revision_sha256,
                            history_start,
                            as_of_session,
                            observed,
                            observed,
                        ],
                    )
                elif tuple(existing) != expected:
                    raise ValueError(
                        "onboarding identifier is already bound to different immutable input"
                    )
                elif storage.first(
                    connection.execute(
                        """
                        SELECT EXISTS (
                            SELECT 1 FROM (
                                SELECT listing_id FROM current_universe_onboarding_listing
                                WHERE onboarding_id = ?
                            ) stored
                            FULL OUTER JOIN unnest(?::VARCHAR[]) requested(listing_id)
                              USING (listing_id)
                            WHERE stored.listing_id IS NULL OR requested.listing_id IS NULL
                        )
                        """,
                        [onboarding_id, sorted(selected_ids)],
                    )
                )[0]:
                    raise ValueError(
                        "onboarding identifier is already bound to a different work scope"
                    )
                seeded = _first_by_key(
                    [
                        (
                            listing.listing_id,
                            listing.symbol,
                            calendar_by_listing_id[listing.listing_id],
                        )
                        for listing in manifest.listings
                        if listing.listing_id in selected_ids
                    ]
                )
                if seeded:
                    with _staged_rows(
                        connection,
                        "onboarding_listing_stage",
                        {
                            "listing_id": pa.array([str(row[0]) for row in seeded]),
                            "symbol": pa.array([str(row[1]) for row in seeded]),
                            "calendar_id": pa.array([str(row[2]) for row in seeded]),
                        },
                    ) as stage:
                        connection.execute(
                            f"""
                        INSERT INTO current_universe_onboarding_listing (
                            onboarding_id, listing_id, symbol, calendar_id, state, failure_code,
                            raw_through, updated_at
                        )
                        SELECT ?, listing_id, symbol, calendar_id, 'PENDING', NULL, NULL, ?
                        FROM {stage}
                        ON CONFLICT (onboarding_id, listing_id) DO NOTHING
                        """,
                            [onboarding_id, observed],
                        )
        finally:
            connection.close()
        return self.current_universe_onboarding_run(onboarding_id)

    def current_universe_onboarding_run(self, onboarding_id: str) -> CurrentUniverseOnboardingRun:
        """Load one durable current-universe onboarding run.

        Raises:
            ValueError: The onboarding run does not exist.

        """
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT onboarding_id, candidate_manifest_hash, acquisition_manifest_id,
                       acquisition_manifest_revision, history_start, as_of_session, lifecycle,
                       quality_admission_hash, research_manifest_id, research_manifest_revision,
                       created_at, updated_at
                FROM current_universe_onboarding WHERE onboarding_id = ?
                """,
                    [onboarding_id],
                )
            )
        finally:
            connection.close()
        if row is None:
            raise ValueError("current-universe onboarding does not exist")
        return CurrentUniverseOnboardingRun(*row)

    def resumable_current_universe_onboarding_input(
        self,
        *,
        market_profile_id: str,
    ) -> tuple[str, dict[str, object], date, date] | None:
        """Read the latest nonterminal onboarding input without exposing any raw data."""
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT onboarding_id, candidate_manifest_json, history_start, as_of_session
                FROM current_universe_onboarding
                WHERE lifecycle IN ('RUNNING', 'DEFERRED')
                  AND acquisition_manifest_id LIKE ?
                  AND (SELECT count(*) FROM current_universe_onboarding_listing unit
                       WHERE unit.onboarding_id = current_universe_onboarding.onboarding_id)
                    = (SELECT listing_count FROM universe_manifest manifest
                       WHERE manifest.manifest_id = acquisition_manifest_id)
                ORDER BY updated_at DESC LIMIT 1
                """,
                    [f"{market_profile_id}:acquisition:%"],
                )
            )
        finally:
            connection.close()
        if row is None:
            return None
        try:
            document = json.loads(str(row[1]))
        except json.JSONDecodeError as exc:
            raise ValueError("persisted candidate manifest JSON is invalid") from exc
        if not isinstance(document, dict):
            raise ValueError("persisted candidate manifest JSON is not an object")
        return str(row[0]), document, row[2], row[3]

    def onboarding_preview(self, onboarding_id: str) -> dict[str, Any] | None:
        """`_onboarding_preview`, holding the Market selection it binds for this call alone when
        it runs outside a Task (the Host's preview of a preparation it polls)."""
        with market_snapshots.held_for_the_call():
            return self._onboarding_preview(onboarding_id)

    def _onboarding_preview(self, onboarding_id: str) -> dict[str, Any] | None:
        """One preparation's onboarding as a preview reads it (PREPARATION_PREVIEW): the
        onboarding the preparation ran (`onboarding_id`), never a later one sharing its candidate
        manifest, such as a maintenance retry of its failed candidates; its candidates, the
        listings it has loaded (audited, so their bars are market facts) and, for each, its last
        session and close, 1-month and 12-month return, 12-month volatility and distance from its
        12-month high, on adjusted closes where the provider gave them. Counts and bars come from
        one read-only snapshot of the workspace's own tables, the stage's buffer, never world's
        publish of another request. None with no such onboarding. Read-only; a preview is never
        an input."""
        tables = world_reads.WORKSPACE
        connection = self._connect(read_only=True)
        try:
            with cast(WorkspaceConnection, connection).snapshot():
                found = storage.first(
                    connection.execute(
                        "SELECT count(*), coalesce(map(list(listing_id) FILTER (WHERE loaded),"
                        " list(symbol) FILTER (WHERE loaded)), map()), max(o.as_of_session)"
                        " FROM (SELECT *, state IN ('QUALITY_ELIGIBLE', 'QUALITY_INELIGIBLE',"
                        " 'FEATURE_READY') AS loaded FROM current_universe_onboarding_listing)"
                        " JOIN current_universe_onboarding AS o USING (onboarding_id)"
                        " WHERE onboarding_id = ?",
                        [onboarding_id],
                    )
                )
                if found is None or not found[0]:
                    return None
                candidates, symbols, as_of = int(found[0]), dict(found[1]), found[2]
                loaded = sorted(symbols)
                row = (
                    storage.first(
                        connection.execute(
                            f"""
                            WITH px AS (
                                SELECT b.listing_id, b.session_date,
                                       max(coalesce(a.adjusted_close, b.close)) AS close
                                FROM {tables["bars"]} AS b
                                LEFT JOIN {tables["adjusted"]} AS a
                                    USING (listing_id, provider, session_date)
                                WHERE b.listing_id IN (SELECT unnest(?::VARCHAR[]))
                                GROUP BY ALL
                            ), ranked AS (
                                SELECT *, row_number() OVER (
                                    PARTITION BY listing_id ORDER BY session_date DESC) AS back
                                FROM px QUALIFY back <= 253
                            ), moves AS (
                                SELECT *, ln(close / lead(close) OVER (
                                    PARTITION BY listing_id ORDER BY back)) AS r
                                FROM ranked
                            ), per AS (
                                SELECT listing_id,
                                       max(session_date) FILTER (WHERE back = 1) AS last_session,
                                       max(close) FILTER (WHERE back = 1) AS last_close,
                                       max(close) FILTER (WHERE back = 22) AS month_ago,
                                       max(close) FILTER (WHERE back = 253) AS year_ago,
                                       stddev_samp(r) * sqrt(252) AS volatility, max(close) AS high
                                FROM moves GROUP BY listing_id
                            )
                            SELECT to_json(coalesce(list({{
                                'listing_id': listing_id, 'last_session': last_session,
                                'last_close': last_close,
                                'return_1m': last_close / month_ago - 1,
                                'return_12m': last_close / year_ago - 1,
                                'volatility_12m': volatility,
                                'from_12m_high': last_close / high - 1}} ORDER BY listing_id), []))
                            FROM per
                            """,
                            [loaded],
                        )
                    )
                    if loaded
                    else None
                )
        finally:
            connection.close()
        listings = [
            {"symbol": symbols.get(item["listing_id"]), **item}
            for item in (json.loads(str(row[0])) if row is not None else [])
        ]
        return {
            "candidates": candidates,
            "loaded": len(loaded),
            "as_of_session": None if as_of is None else str(as_of),
            "listings": listings,
        }

    def current_universe_onboarding_listings(
        self, onboarding_id: str
    ) -> tuple[CurrentUniverseOnboardingListing, ...]:
        """List an onboarding run's listing units in symbol order."""
        connection = self._connect(read_only=True)
        try:
            with (
                closing(
                    connection.sql(
                        """
                SELECT onboarding_id, listing_id, symbol, calendar_id, state, failure_code,
                       raw_through, updated_at
                FROM current_universe_onboarding_listing
                WHERE onboarding_id = ? ORDER BY symbol
                """,
                        params=[onboarding_id],
                    )
                ) as relation,
                relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
            ):
                return tuple(
                    _read_market_records(reader, lambda row: CurrentUniverseOnboardingListing(*row))
                )
        finally:
            connection.close()

    def latest_current_universe_onboarding_disclosure(
        self, *, market_profile_id: str
    ) -> dict[str, object] | None:
        """Return a safe terminal-state summary for operational reporting.

        The disclosure deliberately contains counts and governed failure codes,
        never provider payloads, raw observations, SQL, or physical paths.
        """
        if not holds_market(self):
            return None
        connection = self._connect(read_only=True)
        try:
            run = storage.first(
                connection.execute(
                    """
                SELECT onboarding_id, acquisition_manifest_revision, history_start,
                       as_of_session, lifecycle, research_manifest_revision,
                       (SELECT listing_count FROM universe_manifest m
                        WHERE m.manifest_id = acquisition_manifest_id)
                FROM current_universe_onboarding
                WHERE acquisition_manifest_id LIKE ?
                  AND lifecycle = 'COMPLETED'
                ORDER BY updated_at DESC LIMIT 1
                """,
                    [f"{market_profile_id}:acquisition:%"],
                )
            )
            if run is None:
                return None
            state_rows = connection.execute(
                """
                SELECT state, COUNT(*) AS count
                FROM current_universe_onboarding_listing
                WHERE onboarding_id = ?
                GROUP BY state ORDER BY state
                """,
                [run[0]],
            ).fetchnumpy()
            failure_rows = connection.execute(
                """
                SELECT failure_code, COUNT(*) AS count
                FROM current_universe_onboarding_listing
                WHERE onboarding_id = ? AND failure_code IS NOT NULL
                GROUP BY failure_code ORDER BY failure_code
                """,
                [run[0]],
            ).fetchnumpy()
            quality_reason_rows = connection.execute(
                """
                SELECT reasons_json, count(*) AS listings
                FROM current_universe_quality_admission
                WHERE onboarding_id = ? AND eligible = FALSE
                GROUP BY reasons_json ORDER BY min(listing_id)
                """,
                [run[0]],
            ).fetchnumpy()
        finally:
            connection.close()
        state_counts = dict(
            zip(state_rows["state"].tolist(), state_rows["count"].tolist(), strict=True)
        )
        failure_reason_counts = dict(
            zip(failure_rows["failure_code"].tolist(), failure_rows["count"].tolist(), strict=True)
        )
        for reasons_json, count in zip(
            quality_reason_rows["reasons_json"], quality_reason_rows["listings"], strict=True
        ):
            reasons = json.loads(str(reasons_json))
            if not isinstance(reasons, list):
                raise ValueError("quality-admission reasons are not a list")
            for reason in reasons:
                key = str(reason)
                failure_reason_counts[key] = failure_reason_counts.get(key, 0) + int(count)
        disclosure = {
            "onboarding_id": str(run[0]),
            "acquisition_manifest_revision": str(run[1]),
            "history_start": run[2],
            "as_of_session": run[3],
            "lifecycle": str(run[4]),
            "research_manifest_revision": str(run[5]) if run[5] is not None else None,
            "candidate_listing_count": sum(state_counts.values()),
            "state_counts": state_counts,
            "failure_reason_counts": dict(sorted(failure_reason_counts.items())),
        }
        if sum(state_counts.values()) < int(run[6]):
            disclosure["work_scope"] = "CANDIDATE_REQUALIFICATION"
            disclosure["source_candidate_count"] = int(run[6])
        return disclosure

    def current_hydration_deferred(self, onboarding_id: str) -> HydrationDeferred | None:
        """Return the latest unresolved provider-wide hydration pause, if any."""
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT onboarding_id, deferred_retry_id, failure_code, retry_after_at,
                       observed_workers, next_workers, affected_listing_set_hash,
                       transport_policy_hash, created_at
                FROM current_universe_hydration_deferred
                WHERE onboarding_id = ? AND resolved_at IS NULL
                ORDER BY created_at DESC LIMIT 1
                """,
                    [onboarding_id],
                )
            )
        finally:
            connection.close()
        if row is None:
            return None
        return HydrationDeferred(*row[:3], _utc_aware(row[3]), *row[4:8], _utc_aware(row[8]))

    def hydration_worker_limit(self, onboarding_id: str) -> int | None:
        """Return the latest durable degradation; a task never auto-escalates."""
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT next_workers FROM current_universe_hydration_deferred
                WHERE onboarding_id = ? ORDER BY created_at DESC LIMIT 1
                """,
                    [onboarding_id],
                )
            )
        finally:
            connection.close()
        return int(row[0]) if row is not None else None

    def hydration_defer_count(self, onboarding_id: str) -> int:
        """Count prior provider-wide pauses for deterministic backoff selection."""
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT COUNT(*) FROM current_universe_hydration_deferred
                WHERE onboarding_id = ?
                """,
                    [onboarding_id],
                )
            )
        finally:
            connection.close()
        return int(row[0]) if row is not None else 0

    def record_hydration_deferred(self, deferred: HydrationDeferred) -> None:
        """Persist a provider-wide pause and move its onboarding run to DEFERRED.

        Args:
            deferred: Pause identity, retry time, and reduced worker limit.

        Raises:
            ValueError: Worker counts or a reused pause identity are invalid.

        """
        if deferred.observed_workers < 1 or deferred.next_workers < 1:
            raise ValueError("hydration deferred worker counts must be positive")
        if deferred.next_workers > deferred.observed_workers:
            raise ValueError("hydration deferred cannot increase concurrency")
        connection = self._connect()
        try:
            with storage.transaction(connection):
                existing = storage.first(
                    connection.execute(
                        """
                SELECT onboarding_id, failure_code, retry_after_at, observed_workers,
                       next_workers, affected_listing_set_hash, transport_policy_hash
                FROM current_universe_hydration_deferred
                WHERE deferred_retry_id = ?
                """,
                        [deferred.deferred_retry_id],
                    )
                )
                expected = (
                    deferred.onboarding_id,
                    deferred.failure_code,
                    _utc_naive(deferred.retry_after_at),
                    deferred.observed_workers,
                    deferred.next_workers,
                    deferred.affected_listing_set_hash,
                    deferred.transport_policy_hash,
                )
                if existing is not None and tuple(existing) != expected:
                    raise ValueError(
                        "hydration deferred identity was reused with different content"
                    )
                connection.execute(
                    """
                INSERT INTO current_universe_hydration_deferred VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL
                ) ON CONFLICT (deferred_retry_id) DO NOTHING
                """,
                    [
                        deferred.deferred_retry_id,
                        deferred.onboarding_id,
                        deferred.failure_code,
                        _utc_naive(deferred.retry_after_at),
                        deferred.observed_workers,
                        deferred.next_workers,
                        deferred.affected_listing_set_hash,
                        deferred.transport_policy_hash,
                        _utc_naive(deferred.created_at),
                    ],
                )
                connection.execute(
                    """
                UPDATE current_universe_onboarding
                SET lifecycle = 'DEFERRED', updated_at = ? WHERE onboarding_id = ?
                """,
                    [_utc_naive(deferred.created_at), deferred.onboarding_id],
                )
        finally:
            connection.close()

    def resolve_hydration_deferred(
        self, deferred_retry_id: str, *, observed_at: datetime
    ) -> HydrationDeferred:
        """Resolve a recorded hydration pause and return its durable record."""
        connection = self._connect()
        now = _utc_naive(observed_at)
        try:
            with storage.transaction(connection):
                row = storage.first(
                    connection.execute(
                        """
                SELECT onboarding_id, deferred_retry_id, failure_code, retry_after_at,
                       observed_workers, next_workers, affected_listing_set_hash,
                       transport_policy_hash, created_at, resolved_at
                FROM current_universe_hydration_deferred WHERE deferred_retry_id = ?
                """,
                        [deferred_retry_id],
                    )
                )
                if row is None:
                    raise KeyError(f"unknown hydration deferred: {deferred_retry_id}")
                if row[9] is not None:
                    raise ValueError("hydration deferred is already resolved")
                if now < row[3]:
                    raise ValueError("hydration deferred retry is not due")
                deferred = HydrationDeferred(
                    *row[:3], _utc_aware(row[3]), *row[4:8], _utc_aware(row[8])
                )
                connection.execute(
                    """
                UPDATE current_universe_hydration_deferred SET resolved_at = ?
                WHERE deferred_retry_id = ?
                """,
                    [now, deferred_retry_id],
                )
                connection.execute(
                    """
                UPDATE current_universe_onboarding
                SET lifecycle = 'RUNNING', updated_at = ? WHERE onboarding_id = ?
                """,
                    [now, deferred.onboarding_id],
                )
            return deferred
        finally:
            connection.close()

    def update_current_universe_onboarding_listing(
        self,
        *,
        onboarding_id: str,
        units: Sequence[tuple[str, str, str | None, date | None]],
        observed_at: datetime,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> None:
        """Record deterministic unit-of-work outcomes without provider payloads: distinct units,
        each ``(listing, state, failure code, raw through)``, in one statement. A unit that ends
        refused (`_REFUSED_UNITS`) drops its staged payload in the same transaction: staging
        ends in one step, published (``complete_onboarding_audit``) or refused, since a retry
        fetches its listing again and nothing reads a refused unit's stage."""
        if not units:
            return
        listing_ids, states, failures, throughs = map(list, zip(*units, strict=True))
        if len(set(listing_ids)) != len(listing_ids):
            raise ValueError("onboarding unit updates must name distinct listings")
        refused = [
            item for item, state in zip(listing_ids, states, strict=True) if state in _REFUSED_UNITS
        ]
        held = nullcontext(_connection) if _connection is not None else self.database.transaction()
        with held as connection:
            for table in ("onboarding_raw_stage", "onboarding_action_stage") if refused else ():
                connection.execute(
                    f"DELETE FROM {table} WHERE onboarding_id = ?"
                    " AND listing_id IN (SELECT unnest(?::VARCHAR[]))",
                    [onboarding_id, refused],
                )
            result = connection.execute(
                """
                UPDATE current_universe_onboarding_listing AS unit
                SET state = given.state, failure_code = given.failure_code,
                    raw_through = COALESCE(given.raw_through, unit.raw_through), updated_at = ?
                FROM (
                    SELECT unnest(?::VARCHAR[]) AS listing_id, unnest(?::VARCHAR[]) AS state,
                           unnest(?::VARCHAR[]) AS failure_code, unnest(?::DATE[]) AS raw_through
                ) AS given
                WHERE unit.onboarding_id = ? AND unit.listing_id = given.listing_id
                """,
                [
                    _utc_naive(observed_at),
                    listing_ids,
                    states,
                    failures,
                    throughs,
                    onboarding_id,
                ],
            )
            if result.rowcount != len(units):
                raise ValueError("onboarding listing does not exist")

    def record_current_universe_quality_admission(
        self,
        admissions: Sequence[CurrentUniverseQualityAdmission],
        *,
        outcomes: Sequence[tuple[str, str, str | None, date | None]] = (),
    ) -> None:
        """Persist the original quality thresholds before action-audit admission: distinct units
        of one onboarding, evaluated at one time, in one transaction, each admission with its
        unit's state and, when ineligible, its listing's data quality. `outcomes` are units'
        later states (``update_current_universe_onboarding_listing``): a unit named there is
        written once, in its outcome's state instead of its admission's."""
        if not admissions:
            return
        onboarding_id, evaluated_at = admissions[0].onboarding_id, admissions[0].evaluated_at
        if any(
            item.onboarding_id != onboarding_id or item.evaluated_at != evaluated_at
            for item in admissions
        ):
            raise ValueError("quality admissions recorded together share an onboarding and time")
        observed = _utc_naive(evaluated_at)
        listing_ids = [item.listing_id for item in admissions]
        ineligible = [item for item in admissions if not item.eligible]
        connection = self._connect()
        try:
            with storage.transaction(connection):
                connection.execute(
                    """
                INSERT INTO current_universe_quality_admission
                SELECT ?, unnest(?::VARCHAR[]), unnest(?::BOOLEAN[]), unnest(?::BIGINT[]),
                       unnest(?::BIGINT[]), unnest(?::BIGINT[]), unnest(?::DOUBLE[]),
                       unnest(?::BIGINT[]), unnest(?::VARCHAR[]), ?
                ON CONFLICT (onboarding_id, listing_id) DO UPDATE SET
                    eligible = excluded.eligible,
                    expected_sessions = excluded.expected_sessions,
                    observed_sessions = excluded.observed_sessions,
                    missing_sessions = excluded.missing_sessions,
                    missing_ratio = excluded.missing_ratio,
                    maximum_consecutive_gap = excluded.maximum_consecutive_gap,
                    reasons_json = excluded.reasons_json,
                    evaluated_at = excluded.evaluated_at
                """,
                    [
                        onboarding_id,
                        listing_ids,
                        [item.eligible for item in admissions],
                        [item.expected_sessions for item in admissions],
                        [item.observed_sessions for item in admissions],
                        [item.missing_sessions for item in admissions],
                        [item.missing_ratio for item in admissions],
                        [item.maximum_consecutive_gap for item in admissions],
                        [
                            json.dumps(tuple(item.reasons), separators=(",", ":"))
                            for item in admissions
                        ],
                        observed,
                    ],
                )
                units: dict[str, tuple[str, str, str | None, date | None]] = {
                    item.listing_id: (
                        item.listing_id,
                        "QUALITY_ELIGIBLE" if item.eligible else "QUALITY_INELIGIBLE",
                        None,
                        None,
                    )
                    for item in admissions
                }
                units.update((unit[0], unit) for unit in outcomes)
                self.update_current_universe_onboarding_listing(
                    onboarding_id=onboarding_id,
                    units=list(units.values()),
                    observed_at=evaluated_at,
                    _connection=connection,
                )
                if ineligible:
                    connection.execute(
                        """
                    UPDATE data_quality SET quality_state = 'QUALITY_INELIGIBLE',
                        summary = given.summary, updated_at = ?
                    FROM (
                        SELECT unnest(?::VARCHAR[]) AS listing_id,
                               unnest(?::VARCHAR[]) AS summary
                    ) AS given
                    WHERE data_quality.listing_id = given.listing_id
                    """,
                        [
                            observed,
                            [item.listing_id for item in ineligible],
                            ["; ".join(item.reasons) for item in ineligible],
                        ],
                    )
        finally:
            connection.close()

    def current_universe_quality_admissions(
        self, onboarding_id: str
    ) -> tuple[CurrentUniverseQualityAdmission, ...]:
        """Return canonical quality-gate evidence without returning raw bars."""
        connection = self._connect(read_only=True)
        try:
            with (
                closing(
                    connection.sql(
                        """
                SELECT onboarding_id, listing_id, eligible, expected_sessions,
                       observed_sessions, missing_sessions, missing_ratio,
                       maximum_consecutive_gap, reasons_json, evaluated_at
                FROM current_universe_quality_admission
                WHERE onboarding_id = ?
                ORDER BY listing_id
                """,
                        params=[onboarding_id],
                    )
                ) as relation,
                relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
            ):

                def publish(row: tuple[Any, ...]) -> CurrentUniverseQualityAdmission:
                    try:
                        reasons_value = json.loads(str(row[8]))
                    except json.JSONDecodeError as exc:
                        raise ValueError("persisted quality-admission reasons are invalid") from exc
                    if not isinstance(reasons_value, list) or not all(
                        isinstance(reason, str) for reason in reasons_value
                    ):
                        raise ValueError("persisted quality-admission reasons are invalid")
                    return CurrentUniverseQualityAdmission(
                        onboarding_id=str(row[0]),
                        listing_id=str(row[1]),
                        eligible=bool(row[2]),
                        expected_sessions=int(row[3]),
                        observed_sessions=int(row[4]),
                        missing_sessions=int(row[5]),
                        missing_ratio=float(row[6]),
                        maximum_consecutive_gap=int(row[7]),
                        reasons=tuple(reasons_value),
                        evaluated_at=row[9],
                    )

                return tuple(_read_market_records(reader, publish))
        finally:
            connection.close()

    def latest_quality_admission(self, listing_id: str) -> CurrentUniverseQualityAdmission | None:
        """Return the newest deterministic ten-year qualification for one listing."""
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT onboarding_id, listing_id, eligible, expected_sessions,
                       observed_sessions, missing_sessions, missing_ratio,
                       maximum_consecutive_gap, reasons_json, evaluated_at
                FROM current_universe_quality_admission
                WHERE listing_id = ?
                ORDER BY evaluated_at DESC, onboarding_id DESC LIMIT 1
                """,
                    [listing_id],
                )
            )
        finally:
            connection.close()
        if row is None:
            return None
        return _quality_admission(row)

    def quality_governance_inputs(
        self,
        listing_ids: Sequence[str],
        *,
        through: date,
        cutoff_us: int = world_reads.LATEST,
    ) -> QualityGovernanceInputs:
        """Read a listing set's quality-governance inputs: its admissions from the workspace, its
        market values through ``market_reads``.

        Four set-scoped statements over the rows the per-listing readers
        (``latest_quality_admission``, ``raw_bars`` through ``through``,
        ``actions`` with its provider lookup) return for each listing, so a
        governance pass over a whole manifest costs four scans instead of
        three connection requests and one full-width bar set per listing.
        The per-listing readers stay for their other consumers; this is the
        same rows in the same order, not a second definition of them.
        """
        if not listing_ids or len(set(listing_ids)) != len(listing_ids):
            raise ValueError("market_data_ops.quality_governance_inputs_request_invalid")
        requested = tuple(sorted(listing_ids))
        connection = self._connect(read_only=True)
        try:
            with _market_records(
                connection,
                """
                SELECT onboarding_id, listing_id, eligible, expected_sessions,
                       observed_sessions, missing_sessions, missing_ratio,
                       maximum_consecutive_gap, reasons_json, evaluated_at
                FROM (
                    SELECT *, row_number() OVER (
                        PARTITION BY listing_id
                        ORDER BY evaluated_at DESC, onboarding_id DESC
                    ) AS newest
                    FROM current_universe_quality_admission
                    WHERE listing_id IN (SELECT unnest(?)) AND epoch_us(evaluated_at) <= ?
                )
                WHERE newest = 1
                """,
                [requested, cutoff_us],
                _quality_admission,
            ) as records:
                admissions = {admission.listing_id: admission for admission in records}
        finally:
            connection.close()
        with self.market_reads(cutoff_us=cutoff_us, listings=requested) as (connection, tables):
            series = connection.sql(
                f"""
                SELECT listing_id, session_date, close
                FROM {tables["bars"]}
                WHERE listing_id IN (SELECT unnest(?)) AND session_date <= ?
                ORDER BY listing_id, session_date
                """,
                params=[requested, through],
            ).to_arrow_table()
            mapped = connection.execute(
                f"""
                SELECT listing_id FROM (
                    SELECT listing_id, row_number() OVER (
                        PARTITION BY listing_id ORDER BY effective_from DESC
                    ) AS newest
                    FROM {tables["mappings"]}
                    WHERE listing_id IN (SELECT unnest(?))
                )
                WHERE newest = 1
                """,
                [requested],
            ).fetchnumpy()["listing_id"]
            actions: dict[str, list[CorporateActionEvent]] = {
                str(listing): [] for listing in mapped
            }
            with _market_records(
                connection,
                f"""
                SELECT action.listing_id, action.provider, action.effective_date,
                       action.action_kind, action.new_shares_per_old_share,
                       action.cash_amount, action.provisional, action.provenance
                FROM {tables["actions"]} AS action
                JOIN (
                    SELECT listing_id, provider FROM (
                        SELECT listing_id, provider, row_number() OVER (
                            PARTITION BY listing_id ORDER BY effective_from DESC
                        ) AS newest
                        FROM {tables["mappings"]}
                        WHERE listing_id IN (SELECT unnest(?))
                    )
                    WHERE newest = 1
                ) AS mapping
                  ON mapping.listing_id = action.listing_id
                 AND mapping.provider = action.provider
                WHERE action.status = 'ACTIVE'
                ORDER BY action.listing_id, action.effective_date, action.action_kind
                """,
                [requested],
                lambda row: CorporateActionEvent(*row),
            ) as records:
                for action in records:
                    actions[action.listing_id].append(action)
        return QualityGovernanceInputs(
            admissions=admissions,
            raw_close_series=series,
            actions={listing_id: tuple(events) for listing_id, events in actions.items()},
        )

    def admit_current_universe_maintenance(
        self,
        manifest: UniverseManifest,
        *,
        maintenance_id: str,
        as_of_session: date,
        observed_at: datetime,
    ) -> CurrentUniverseMaintenanceRun:
        """Persist one resumable 45-day refresh over a frozen research manifest."""
        self.bootstrap(manifest)
        observed = _utc_naive(observed_at)
        connection = self._connect()
        try:
            with storage.transaction(connection):
                existing = storage.first(
                    connection.execute(
                        """
                SELECT research_manifest_id, research_manifest_revision, as_of_session
                FROM current_universe_maintenance WHERE maintenance_id = ?
                """,
                        [maintenance_id],
                    )
                )
                expected = (manifest.manifest_id, manifest.revision_sha256, as_of_session)
                if existing is None:
                    connection.execute(
                        """
                    INSERT INTO current_universe_maintenance VALUES (?, ?, ?, ?, 'RUNNING', ?, ?)
                    """,
                        [maintenance_id, *expected, observed, observed],
                    )
                elif tuple(existing) != expected:
                    raise ValueError("maintenance identifier is bound to different immutable input")
                seeded = _first_by_key(
                    [(listing.listing_id, listing.symbol) for listing in manifest.listings]
                )
                if seeded:
                    with _staged_rows(
                        connection,
                        "maintenance_listing_stage",
                        {
                            "listing_id": pa.array([str(row[0]) for row in seeded]),
                            "symbol": pa.array([str(row[1]) for row in seeded]),
                        },
                    ) as stage:
                        connection.execute(
                            f"""
                        INSERT INTO current_universe_maintenance_listing (
                            maintenance_id, listing_id, symbol, state, failure_code, raw_through,
                            change_json, attempt_count, updated_at
                        )
                        SELECT ?, listing_id, symbol, 'PENDING', NULL, NULL, NULL, 0, ?
                        FROM {stage}
                        ON CONFLICT (maintenance_id, listing_id) DO NOTHING
                        """,
                            [maintenance_id, observed],
                        )
        finally:
            connection.close()
        return self.current_universe_maintenance_run(maintenance_id)

    def current_universe_maintenance_run(
        self, maintenance_id: str
    ) -> CurrentUniverseMaintenanceRun:
        """Load one durable current-universe maintenance run."""
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT maintenance_id, research_manifest_id, research_manifest_revision,
                       as_of_session, lifecycle, created_at, updated_at
                FROM current_universe_maintenance WHERE maintenance_id = ?
                """,
                    [maintenance_id],
                )
            )
        finally:
            connection.close()
        if row is None:
            raise ValueError("current-universe maintenance does not exist")
        return CurrentUniverseMaintenanceRun(*row)

    def current_universe_maintenance_counts(self, maintenance_id: str) -> tuple[int, int, int]:
        """One maintenance's units, and those UPDATED and FAILED, counted in the engine.

        The counts ``current_universe_maintenance_listings`` would give, without reading or
        parsing any unit's change document: what a run's progress reports.
        """
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT count(*), count(*) FILTER (WHERE state = 'UPDATED'),
                       count(*) FILTER (WHERE state = 'FAILED')
                FROM current_universe_maintenance_listing WHERE maintenance_id = ?
                """,
                    [maintenance_id],
                )
            )
        finally:
            connection.close()
        assert row is not None
        return int(row[0]), int(row[1]), int(row[2])

    def current_universe_maintenance_listings(
        self, maintenance_id: str
    ) -> tuple[CurrentUniverseMaintenanceListing, ...]:
        """Every unit of one maintenance, readable from a table bootstrap has not upgraded.

        The plan and the pages read maintenance records without writing, so
        a workspace whose table predates ``attempt_count`` or the grant
        columns is read by the columns it has: no attempts counted, no grant
        held. A grant is read only from a row carrying both its receipt and
        its wait; a half-present pair is not a grant.
        """
        connection = self._connect(read_only=True)
        try:
            columns = self._maintenance_listing_columns(connection)

            def present(name: str, absent: str) -> str:
                return name if name in columns else absent

            with (
                closing(
                    connection.sql(
                        f"""
                SELECT maintenance_id, listing_id, symbol, state, failure_code, raw_through,
                       change_json, {present("attempt_count", "0")}, updated_at,
                       {present("retry_grant_receipt_hash", "NULL")},
                       {present("retry_grant_wait_until", "NULL")},
                       {present("retry_grant_consumed_at", "NULL")}
                FROM current_universe_maintenance_listing
                WHERE maintenance_id = ? ORDER BY symbol
                """,
                        params=[maintenance_id],
                    )
                ) as relation,
                relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
            ):

                def publish(row: tuple[Any, ...]) -> CurrentUniverseMaintenanceListing:
                    return CurrentUniverseMaintenanceListing(
                        *row[:6],
                        json.loads(str(row[6])) if row[6] is not None else None,
                        int(row[7]),
                        row[8],
                        _maintenance_retry_grant(row[9], row[10], row[11]),
                    )

                return tuple(_read_market_records(reader, publish))
        finally:
            connection.close()

    @staticmethod
    def _maintenance_listing_columns(connection: duckdb.DuckDBPyConnection) -> set[str]:
        return {
            name for _, name, *_ in table_info(connection, "current_universe_maintenance_listing")
        }

    def seed_current_universe_maintenance_verified_prefix(
        self,
        *,
        source_maintenance_id: str,
        target_maintenance_id: str,
        excluded_listing_ids: tuple[str, ...],
        observed_at: datetime,
    ) -> tuple[str, ...]:
        """Reuse durable successful listing units across an authorization or membership boundary.

        A listing-scoped full-history authorization, or a day's list left without some of its
        candidates, changes the maintenance execution identity, but it does not invalidate
        successful rolling units of the same listing from the same as-of session and policy
        generation.  Preserve their exact change documents so downstream feature invalidation
        still sees the verified prefix; authorized listings always remain pending.
        """
        if source_maintenance_id == target_maintenance_id:
            return ()
        observed = _utc_naive(observed_at)
        excluded = set(excluded_listing_ids)
        connection = self._connect()
        try:
            with storage.transaction(connection):
                source = storage.first(
                    connection.execute(
                        """
                SELECT as_of_session
                FROM current_universe_maintenance WHERE maintenance_id = ?
                """,
                        [source_maintenance_id],
                    )
                )
                if source is None:
                    return ()
                target = storage.first(
                    connection.execute(
                        """
                SELECT as_of_session
                FROM current_universe_maintenance WHERE maintenance_id = ?
                """,
                        [target_maintenance_id],
                    )
                )
                if target is None:
                    raise ValueError("target current-universe maintenance does not exist")
                if tuple(source) != tuple(target):
                    raise ValueError("verified maintenance prefix has different immutable inputs")
                seeded = connection.execute(
                    """
                    UPDATE current_universe_maintenance_listing AS target
                    SET state = 'UPDATED', failure_code = NULL, raw_through = source.raw_through,
                        change_json = source.change_json, updated_at = ?
                    FROM current_universe_maintenance_listing AS source
                    WHERE source.maintenance_id = ? AND source.state = 'UPDATED'
                      AND source.change_json IS NOT NULL AND target.maintenance_id = ?
                      AND target.listing_id = source.listing_id AND target.state = 'PENDING'
                      AND target.symbol = source.symbol
                      AND NOT EXISTS (
                          SELECT 1 FROM (SELECT unnest(?::VARCHAR[]) AS id) AS excluded
                          WHERE excluded.id = target.listing_id
                      )
                    RETURNING target.listing_id
                    """,
                    [observed, source_maintenance_id, target_maintenance_id, sorted(excluded)],
                ).fetchnumpy()["listing_id"]
            return tuple(sorted(seeded))
        finally:
            connection.close()

    def begin_current_universe_maintenance_listing_attempt(
        self,
        *,
        maintenance_id: str,
        listing_ids: Sequence[str],
        observed_at: datetime,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> None:
        """Record one resumable attempt of each listing, as one statement, before any
        Provider call; a listing that is not pending refuses them all.

        An attempt consumes a held retry grant: the grant was for this
        attempt, whatever its outcome, so a later restart or continuation
        cannot spend it again.

        ``_connection`` is the caller's open transaction, which the caller commits.
        """
        observed = _utc_naive(observed_at)
        held = nullcontext(_connection) if _connection is not None else self.database.transaction()
        with held as connection:
            result = connection.execute(
                """
                UPDATE current_universe_maintenance_listing
                SET attempt_count = attempt_count + 1, updated_at = ?,
                    retry_grant_consumed_at = CASE
                        WHEN retry_grant_receipt_hash IS NOT NULL
                             AND retry_grant_consumed_at IS NULL THEN ?
                        ELSE retry_grant_consumed_at END
                WHERE maintenance_id = ? AND state = 'PENDING'
                  AND listing_id IN (SELECT unnest(?::VARCHAR[]))
                """,
                [observed, observed, maintenance_id, list(listing_ids)],
            )
            if result.rowcount != len(listing_ids):
                raise ValueError("maintenance listing is not pending")

    def requeue_failed_current_universe_maintenance_listings(
        self,
        *,
        maintenance_id: str,
        maximum_attempts: int,
        excluded_failure_codes: tuple[str, ...] = (),
        retry_grants: Mapping[str, tuple[str, datetime]] | None = None,
        observed_at: datetime,
    ) -> tuple[str, ...]:
        """Reopen only failed units that still have one governed attempt left.

        ``retry_grants`` maps a failed unit to the elapsed wait (execution
        receipt, wait instant) that grants it one more attempt past the
        budget. Granting is recorded on the row and held until the attempt
        begins; the same wait grants once, so a unit already granted by this
        receipt and instant (held or consumed) is not reopened by it again.
        A non-retryable failure is never reopened, granted or not.
        """
        if maximum_attempts < 1:
            raise ValueError("maximum maintenance attempts must be positive")
        connection = self._connect()
        try:
            exclusion_clause = ""
            exclusion_parameters: list[object] = []
            if excluded_failure_codes:
                placeholders = ",".join("?" for _ in excluded_failure_codes)
                exclusion_clause = f"AND failure_code NOT IN ({placeholders})"
                exclusion_parameters.extend(excluded_failure_codes)
            with storage.transaction(connection):
                rows = (
                    connection.execute(
                        f"""
                UPDATE current_universe_maintenance_listing
                SET state = 'PENDING', failure_code = NULL, updated_at = ?
                WHERE maintenance_id = ? AND state = 'FAILED' AND attempt_count < ?
                  {exclusion_clause}
                RETURNING listing_id
                """,
                        [
                            _utc_naive(observed_at),
                            maintenance_id,
                            maximum_attempts,
                            *exclusion_parameters,
                        ],
                    )
                    .fetchnumpy()["listing_id"]
                    .tolist()
                )
                if retry_grants:
                    granted = connection.execute(
                        f"""
                        UPDATE current_universe_maintenance_listing AS listing
                        SET state = 'PENDING', failure_code = NULL, updated_at = ?,
                            retry_grant_receipt_hash = retry.receipt_hash,
                            retry_grant_wait_until = retry.wait_until,
                            retry_grant_consumed_at = NULL
                        FROM (
                            SELECT unnest(?::VARCHAR[]) AS listing_id,
                                   unnest(?::VARCHAR[]) AS receipt_hash,
                                   unnest(?::TIMESTAMP[]) AS wait_until
                        ) AS retry
                        WHERE listing.maintenance_id = ? AND listing.listing_id = retry.listing_id
                          AND listing.state = 'FAILED'
                          AND NOT (listing.retry_grant_receipt_hash
                                   IS NOT DISTINCT FROM retry.receipt_hash
                                   AND listing.retry_grant_wait_until
                                   IS NOT DISTINCT FROM retry.wait_until)
                          {exclusion_clause}
                        RETURNING listing.listing_id
                        """,
                        [
                            _utc_naive(observed_at),
                            list(retry_grants),
                            [value[0] for value in retry_grants.values()],
                            [_utc_naive(value[1]) for value in retry_grants.values()],
                            maintenance_id,
                            *exclusion_parameters,
                        ],
                    ).fetchnumpy()["listing_id"]
                    rows.extend(granted.tolist())
                if rows:
                    connection.execute(
                        """
                    UPDATE current_universe_maintenance
                    SET lifecycle = 'RUNNING', updated_at = ?
                    WHERE maintenance_id = ?
                    """,
                        [_utc_naive(observed_at), maintenance_id],
                    )
            return tuple(sorted(rows))
        finally:
            connection.close()

    def update_current_universe_maintenance_listing(
        self,
        *,
        maintenance_id: str,
        listing_id: str,
        state: str,
        observed_at: datetime,
        failure_code: str | None = None,
        raw_through: date | None = None,
        change_document: dict[str, object] | None = None,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> None:
        """Update one maintenance listing's state and observed evidence.

        ``_connection`` is the caller's open transaction, which the caller commits.
        """
        connection = _connection or self._connect()
        try:
            result = connection.execute(
                """
                UPDATE current_universe_maintenance_listing
                SET state = ?, failure_code = ?, raw_through = COALESCE(?, raw_through),
                    change_json = COALESCE(?, change_json), updated_at = ?
                WHERE maintenance_id = ? AND listing_id = ?
                """,
                [
                    state,
                    failure_code,
                    raw_through,
                    json.dumps(change_document, sort_keys=True, default=str)
                    if change_document is not None
                    else None,
                    _utc_naive(observed_at),
                    maintenance_id,
                    listing_id,
                ],
            )
            if result.rowcount == 0:
                raise ValueError("maintenance listing does not exist")
        finally:
            if _connection is None:
                connection.close()

    def _complete_maintenance_listings(
        self,
        updates: Sequence[tuple[str, date, dict[str, object]]],
        *,
        maintenance_id: str,
        observed_at: datetime,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> None:
        """Mark each listing UPDATED, as one statement, with the session its bars reach and its
        change document; a listing the run does not hold refuses them all.

        ``_connection`` is the caller's open transaction, which the caller commits.
        """
        documents = [json.dumps(row[2], sort_keys=True, default=str) for row in updates]
        columns = {
            "listing_id": pa.array([row[0] for row in updates], pa.string()),
            "raw_through": pa.array([row[1] for row in updates], pa.date32()),
            "change_json": pa.array(documents, pa.string()),
        }
        held = nullcontext(_connection) if _connection is not None else self.database.transaction()
        with (
            held as connection,
            _staged_rows(connection, "completed_maintenance_listings", columns) as staged,
        ):
            result = connection.execute(
                f"""
                UPDATE current_universe_maintenance_listing AS listing
                SET state = 'UPDATED', failure_code = NULL, raw_through = done.raw_through,
                    change_json = done.change_json, updated_at = ?
                FROM {staged} AS done
                WHERE listing.maintenance_id = ? AND listing.listing_id = done.listing_id
                """,
                [_utc_naive(observed_at), maintenance_id],
            )
            if result.rowcount != len(updates):
                raise ValueError("maintenance listing does not exist")

    def set_current_universe_maintenance_lifecycle(
        self,
        maintenance_id: str,
        *,
        lifecycle: str,
        observed_at: datetime,
    ) -> None:
        """Set the lifecycle and observation time of a maintenance run."""
        connection = self._connect()
        try:
            result = connection.execute(
                """
                UPDATE current_universe_maintenance SET lifecycle = ?, updated_at = ?
                WHERE maintenance_id = ?
                """,
                [lifecycle, _utc_naive(observed_at), maintenance_id],
            )
            if result.rowcount == 0:
                raise ValueError("current-universe maintenance does not exist")
        finally:
            connection.close()

    def set_current_universe_onboarding_lifecycle(
        self,
        onboarding_id: str,
        *,
        lifecycle: str,
        observed_at: datetime,
    ) -> None:
        """Set the lifecycle and observation time of an onboarding run."""
        connection = self._connect()
        try:
            result = connection.execute(
                """
                UPDATE current_universe_onboarding SET lifecycle = ?, updated_at = ?
                WHERE onboarding_id = ?
                """,
                [lifecycle, _utc_naive(observed_at), onboarding_id],
            )
            if result.rowcount == 0:
                raise ValueError("current-universe onboarding does not exist")
        finally:
            connection.close()

    def complete_current_universe_onboarding(
        self,
        *,
        onboarding_id: str,
        research_manifest: UniverseManifest,
        quality_admission_hash: str,
        observed_at: datetime,
    ) -> CurrentUniverseOnboardingRun:
        """Publish the quality-qualified manifest link as the terminal outcome."""
        self.bootstrap(research_manifest)
        connection = self._connect()
        try:
            result = connection.execute(
                """
                UPDATE current_universe_onboarding
                SET lifecycle = 'COMPLETED', quality_admission_hash = ?, research_manifest_id = ?,
                    research_manifest_revision = ?, updated_at = ?
                WHERE onboarding_id = ?
                """,
                [
                    quality_admission_hash,
                    research_manifest.manifest_id,
                    research_manifest.revision_sha256,
                    _utc_naive(observed_at),
                    onboarding_id,
                ],
            )
            if result.rowcount == 0:
                raise ValueError("current-universe onboarding does not exist")
        finally:
            connection.close()
        return self.current_universe_onboarding_run(onboarding_id)

    @staticmethod
    def _assert_manifest_scope(manifest: UniverseManifest, listing_ids: Iterable[str]) -> None:
        allowed = {item.listing_id for item in manifest.listings}
        if any(listing_id not in allowed for listing_id in listing_ids):
            raise ValueError("data operation contains a listing outside the frozen manifest")

    @staticmethod
    def _current_actions(
        connection: duckdb.DuckDBPyConnection,
        listing_id: str,
        provider: str,
        tables: Mapping[str, str] = world_reads.WORKSPACE,
    ) -> tuple[CorporateActionEvent, ...]:
        with (
            closing(
                connection.sql(
                    f"""
            SELECT listing_id, provider, effective_date, action_kind,
                   new_shares_per_old_share, cash_amount, provisional, provenance
            FROM {tables["actions"]}
            WHERE listing_id = ? AND provider = ? AND status = 'ACTIVE'
            ORDER BY effective_date, action_kind
            """,
                    params=[listing_id, provider],
                )
            ) as relation,
            relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
        ):
            return tuple(_read_market_records(reader, lambda row: CorporateActionEvent(*row)))

    @staticmethod
    def _record_action_revision(
        connection: duckdb.DuckDBPyConnection,
        event: CorporateActionEvent,
        *,
        revision_kind: str,
        prior_payload_hash: str | None,
        next_payload_hash: str | None,
        observed_at: datetime,
    ) -> None:
        revision_id = _canonical_hash(
            {
                "listing_id": event.listing_id,
                "provider": event.provider,
                "effective_date": event.effective_date,
                "action_kind": event.action_kind,
                "revision_kind": revision_kind,
                "prior_payload_hash": prior_payload_hash,
                "next_payload_hash": next_payload_hash,
            }
        )
        appended = connection.execute(
            """
            INSERT INTO corporate_action_revision (
                revision_id, listing_id, provider, effective_date, action_kind,
                revision_kind, prior_payload_hash, next_payload_hash, observed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT DO NOTHING
            RETURNING revision_id
            """,
            [
                revision_id,
                event.listing_id,
                event.provider,
                event.effective_date,
                event.action_kind,
                revision_kind,
                prior_payload_hash,
                next_payload_hash,
                observed_at,
            ],
        )
        written = appended.fetchnumpy()["revision_id"].tolist()
        if written:
            record_revisions(connection, "actions", written, observed_at)
        else:
            _record_reapplications(
                connection,
                "corporate_action_revision",
                "SELECT ?",
                [revision_id],
            )

    def _upsert_actions_by_listing(
        self,
        connection: duckdb.DuckDBPyConnection,
        events: Sequence[CorporateActionEvent],
        *,
        observed_at: Mapping[str, datetime],
    ) -> dict[str, tuple[int, int]]:
        """Upsert many events, each observed at its listing's time in ``observed_at``; each
        listing's counts of INSERTED and of CORRECTED or RESTORED.

        The outcome of every event is the one ``_upsert_action`` decides -- the current rows of
        the events' keys, with their hash and status, are read in one statement; an event without
        a current row is inserted, one whose current row already holds it ACTIVE is UNCHANGED, and
        the rest, or a key this call already rewrote, are judged one by one -- and the inserts,
        the bulk of a first hydration, land as one relation instead of one statement each.
        """
        if not events:
            return {}
        natural_keys = [
            (event.listing_id, event.provider, event.effective_date, event.action_kind)
            for event in events
        ]
        found = connection.execute(
            """
            SELECT scope.position, current.payload_hash, current.status
            FROM (
                SELECT unnest(?::VARCHAR[]) AS listing_id, unnest(?::VARCHAR[]) AS provider,
                       unnest(?::DATE[]) AS effective_date, unnest(?::VARCHAR[]) AS action_kind,
                       generate_subscripts(?::VARCHAR[], 1) - 1 AS position
            ) AS scope
            JOIN corporate_action_current AS current
              USING (listing_id, provider, effective_date, action_kind)
            """,
            [*map(list, zip(*natural_keys, strict=True)), [event.listing_id for event in events]],
        ).fetchnumpy()
        existing = {
            natural_keys[index]: (str(digest), str(status))
            for index, digest, status in zip(
                found["position"].tolist(),
                found["payload_hash"].tolist(),
                found["status"].tolist(),
                strict=True,
            )
        }
        tally: dict[str, list[int]] = {event.listing_id: [0, 0] for event in events}
        fresh: list[CorporateActionEvent] = []
        changed: list[CorporateActionEvent] = []
        seen: set[tuple[str, str, date, str]] = set()
        rewritten: set[tuple[str, str, date, str]] = set()
        for event, key in zip(events, natural_keys, strict=True):
            current = existing.get(key)
            if (
                current is not None
                and current[1] == "ACTIVE"
                and key not in rewritten
                and current[0] == _action_hash(event)
            ):
                continue
            if key in existing or key in seen:
                outcome = self._upsert_action(
                    connection, event, observed_at=observed_at[event.listing_id]
                )
                if outcome != "UNCHANGED":
                    rewritten.add(key)
                tally[event.listing_id][0] += int(outcome == "INSERTED")
                tally[event.listing_id][1] += int(outcome in {"CORRECTED", "RESTORED"})
                if outcome != "UNCHANGED":
                    changed.append(event)
                continue
            seen.add(key)
            fresh.append(event)
        _record_events(connection, changed, observed_at)
        if fresh:
            stage = "corporate_action_stage"
            connection.register(
                stage,
                pa.table(
                    {
                        "listing_id": pa.array([e.listing_id for e in fresh], pa.string()),
                        "provider": pa.array([e.provider for e in fresh], pa.string()),
                        "effective_date": pa.array([e.effective_date for e in fresh], pa.date32()),
                        "action_kind": pa.array([e.action_kind for e in fresh], pa.string()),
                        "new_shares_per_old_share": pa.array(
                            [e.new_shares_per_old_share for e in fresh], pa.float64()
                        ),
                        "cash_amount": pa.array([e.cash_amount for e in fresh], pa.float64()),
                        "provisional": pa.array([e.provisional for e in fresh], pa.bool_()),
                        "provenance": pa.array([e.provenance for e in fresh], pa.string()),
                        "payload_hash": pa.array([_action_hash(e) for e in fresh], pa.string()),
                        "observed_at": pa.array(
                            [observed_at[e.listing_id] for e in fresh], pa.timestamp("us")
                        ),
                    }
                ),
            )
            try:
                target = market_snapshots.pending_table(self.path, "corporate_action_current")
                connection.execute(
                    f"""
                    INSERT INTO {target}
                    SELECT listing_id, provider, effective_date, action_kind,
                           new_shares_per_old_share, cash_amount, provisional, provenance,
                           payload_hash, 'ACTIVE', observed_at
                    FROM {stage}
                    """
                )
                record_delta(
                    connection,
                    "actions",
                    f"FROM {stage}",
                    "effective_date",
                    None,
                    row_key="action_kind",
                )
            finally:
                connection.unregister(stage)
            for event in fresh:
                tally[event.listing_id][0] += 1
        return {listing: (inserted, corrected) for listing, (inserted, corrected) in tally.items()}

    def _upsert_action(
        self,
        connection: duckdb.DuckDBPyConnection,
        event: CorporateActionEvent,
        *,
        observed_at: datetime,
    ) -> str:
        """Return INSERTED, CORRECTED, RESTORED, or UNCHANGED."""
        digest = _action_hash(event)
        existing = storage.first(
            connection.execute(
                """
            SELECT payload_hash, status FROM corporate_action_current
            WHERE listing_id = ? AND provider = ? AND effective_date = ? AND action_kind = ?
            """,
                [event.listing_id, event.provider, event.effective_date, event.action_kind],
            )
        )
        if existing == (digest, "ACTIVE"):
            return "UNCHANGED"
        target = market_snapshots.pending_table(self.path, "corporate_action_current")
        connection.execute(
            f"""
            INSERT OR REPLACE INTO {target}
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?)
            """,
            [
                event.listing_id,
                event.provider,
                event.effective_date,
                event.action_kind,
                event.new_shares_per_old_share,
                event.cash_amount,
                event.provisional,
                event.provenance,
                digest,
                observed_at,
            ],
        )
        if existing is None:
            return "INSERTED"
        prior_hash, prior_status = str(existing[0]), str(existing[1])
        revision_kind = (
            "RESTORED" if prior_status == "RETRACTED" and prior_hash == digest else "CORRECTED"
        )
        self._record_action_revision(
            connection,
            event,
            revision_kind=revision_kind,
            prior_payload_hash=prior_hash,
            next_payload_hash=digest,
            observed_at=observed_at,
        )
        return revision_kind

    def _retract_absent_actions(
        self,
        connection: duckdb.DuckDBPyConnection,
        observations: Sequence[ActionAuditObservation],
        observed_natural_keys: Sequence[set[tuple[date, str]]],
    ) -> list[int]:
        """Retract each observation's active actions in its window that it did not observe; its
        count each, every listing's active actions read in one statement and every retraction
        written in one statement per table, each at its observation's time."""
        observed = [
            (item.listing_id, day, kind)
            for item, keys in zip(observations, observed_natural_keys, strict=True)
            for day, kind in keys
        ]
        retractions = _market_evidence_batches(
            connection,
            """
            SELECT current.listing_id, current.provider, current.effective_date,
                   current.action_kind, current.new_shares_per_old_share, current.cash_amount,
                   current.provisional, current.provenance, current.payload_hash
            FROM corporate_action_current AS current
            JOIN (
                SELECT unnest(?::VARCHAR[]) AS listing_id, unnest(?::VARCHAR[]) AS provider,
                       unnest(?::DATE[]) AS history_start, unnest(?::DATE[]) AS history_end
            ) AS bounds
              ON current.listing_id = bounds.listing_id AND current.provider = bounds.provider
             AND current.effective_date BETWEEN bounds.history_start AND bounds.history_end
            WHERE current.status = 'ACTIVE'
              AND NOT EXISTS (
                  SELECT 1 FROM (
                      SELECT unnest(?::VARCHAR[]) AS listing_id,
                             unnest(?::DATE[]) AS effective_date,
                             unnest(?::VARCHAR[]) AS action_kind
                  ) AS observed
                  WHERE observed.listing_id = current.listing_id
                    AND observed.effective_date = current.effective_date
                    AND observed.action_kind = current.action_kind
              )
            ORDER BY current.listing_id, current.effective_date, current.action_kind
            """,
            [
                [item.listing_id for item in observations],
                [item.provider for item in observations],
                [item.history_start for item in observations],
                [item.history_end for item in observations],
                [listing for listing, _, _ in observed],
                [day for _, day, _ in observed],
                [kind for _, _, kind in observed],
            ],
        )
        target = market_snapshots.pending_table(self.path, "corporate_action_current")
        counts = []
        parts = []  # each observation's retractions, with its place and observed time
        for index, item in enumerate(observations):
            batches = retractions.pop(item.listing_id, ())
            found = pa.Table.from_batches(batches) if batches else None
            counts.append(found.num_rows if found is not None else 0)
            if found is not None and found.num_rows:
                parts.append(
                    found.append_column(
                        "item", pa.repeat(pa.scalar(index, pa.int64()), found.num_rows)
                    ).append_column(
                        "observed_at",
                        pa.repeat(pa.scalar(item.observed_at, pa.timestamp("us")), found.num_rows),
                    )
                )
        if not parts:
            return counts
        retracted = pa.concat_tables(parts)
        name = "retracted_market_actions"
        revisions = (
            "retracted_market_action_revisions"  # each retraction's revision id, hashed once
        )
        connection.register(name, retracted)
        try:
            connection.register(
                revisions,
                sql_row_hashes(
                    connection,
                    f"SELECT {retracted_action_revision_wire('retracted')} AS revision_id, item,"
                    " listing_id, provider, effective_date, action_kind, payload_hash, observed_at"
                    f" FROM {name} AS retracted",
                    hashed=("revision_id",),
                ),
            )
            connection.execute(
                f"""
                INSERT OR REPLACE INTO {target}
                SELECT listing_id, provider, effective_date, action_kind,
                       new_shares_per_old_share, cash_amount, provisional, provenance,
                       payload_hash, 'RETRACTED', observed_at
                FROM {name}
                """
            ).complete()
            with closing(
                connection.sql(
                    f"""
                    INSERT INTO corporate_action_revision (
                        revision_id, listing_id, provider, effective_date, action_kind,
                        revision_kind, prior_payload_hash, next_payload_hash, observed_at
                    )
                    SELECT revision_id, listing_id, provider,
                           effective_date, action_kind, 'RETRACTED', payload_hash, NULL,
                           observed_at
                    FROM {revisions}
                    ORDER BY item, effective_date, action_kind
                    ON CONFLICT DO NOTHING
                    RETURNING revision_id, observed_at
                    """
                )
            ) as inserted:
                appended = inserted.to_arrow_table()
            reapplied = appended.num_rows < retracted.num_rows
            if reapplied:
                # A retraction repeated after its revert takes its journal seq after the
                # appended revisions' and before the keys': their insert goes first, alone.
                record_revisions(
                    connection,
                    "actions",
                    appended.column("revision_id"),
                    appended.column("observed_at"),
                )
                with _staged_rows(
                    connection,
                    "new_retractions",
                    {"revision_id": appended.column("revision_id")},
                ) as written:
                    _record_reapplications(
                        connection,
                        "corporate_action_revision",
                        f"SELECT revision_id FROM {revisions}"
                        f" ANTI JOIN {written} USING (revision_id)",
                        [],
                    )
            record_delta(
                connection,
                "actions",
                f"SELECT * FROM {name}",
                "effective_date",
                None,
                row_key="action_kind",
                revisions=None if reapplied else appended,
            )
        finally:
            with suppress(duckdb.Error):
                connection.unregister(revisions)
            connection.unregister(name)
        return counts

    def stage_onboarding_batch(
        self,
        manifest: UniverseManifest,
        batches: Sequence[tuple[SanitizedColumns, str]],
        *,
        onboarding_id: str,
        observed_at: datetime,
        provisional: Mapping[str, date] = MappingProxyType({}),
    ) -> dict[str, date]:
        """Retain sanitized payloads for audit/resume without publishing canonical rows: each of
        its own listings and with its own ingestion id, in one transaction, each listing's stage
        replaced and its unit RAW_READY through its last session. `provisional` names by listing
        the session its source has not settled. Return the committed through dates by listing for
        the unit observer."""
        payload = pa.concat_tables(
            batch.bars.append_column(
                "ingestion_id", pa.array([ingestion_id] * batch.bars.num_rows, pa.string())
            ).append_column("item", pa.array(np.full(batch.bars.num_rows, index), pa.int64()))
            for index, (batch, ingestion_id) in enumerate(batches)
        )
        with self.database.transaction() as connection:
            connection.register("onboarding_payload", payload)
            try:
                found = connection.execute(
                    "SELECT listing_id, max(session_date) AS through,"
                    " count(DISTINCT item) AS owners FROM onboarding_payload"
                    " GROUP BY listing_id ORDER BY min(item), listing_id"
                ).fetchnumpy()
                staged = found["listing_id"].tolist()
                self._assert_manifest_scope(manifest, staged)
                if (found["owners"] != 1).any():
                    raise ValueError("payloads staged together must name distinct listings")
                through_by_listing = dict(
                    zip(staged, found["through"].astype("datetime64[D]").tolist(), strict=True)
                )
                for table in ("onboarding_raw_stage", "onboarding_action_stage"):
                    connection.execute(
                        f"DELETE FROM {table} WHERE onboarding_id = ? AND listing_id IN"
                        " (SELECT listing_id FROM onboarding_payload)",
                        [onboarding_id],
                    )
                connection.execute(
                    "INSERT INTO onboarding_raw_stage SELECT ?, ingestion_id, ?, "
                    + _ONBOARDING_BARS
                    + " FROM onboarding_payload",
                    [onboarding_id, _utc_naive(observed_at)],
                )
            finally:
                connection.unregister("onboarding_payload")
            actions = [action for batch, _ in batches for action in batch.actions]
            if actions:
                connection.register(
                    "onboarding_actions", pa.Table.from_pylist([vars(a) for a in actions])
                )
                try:
                    connection.execute(
                        "INSERT INTO onboarding_action_stage SELECT ?, "
                        + _ONBOARDING_ACTIONS
                        + " FROM onboarding_actions",
                        [onboarding_id],
                    )
                finally:
                    connection.unregister("onboarding_actions")
            self.update_current_universe_onboarding_listing(
                onboarding_id=onboarding_id,
                units=[
                    (listing, "RAW_READY", None, through)
                    for listing, through in through_by_listing.items()
                ],
                observed_at=observed_at,
                _connection=connection,
            )
            self.record_provisional_bars(
                provisional, observed_at=observed_at, _connection=connection
            )
        return through_by_listing

    def _onboarding_bar_table(
        self, onboarding_id: str, listing_ids: Sequence[str], *, through: date
    ) -> pa.Table:
        """Read each staged listing's overlay on durable history, in listing and session order.
        A listing with no stage has no rows.
        """
        with self._connect(read_only=True) as connection:
            table: pa.Table = connection.sql(
                f"WITH staged AS (SELECT DISTINCT listing_id FROM onboarding_raw_stage"
                " WHERE onboarding_id = $onboarding"
                " AND listing_id IN (SELECT unnest($listings::VARCHAR[])))"
                f" SELECT {_ONBOARDING_BARS} FROM onboarding_raw_stage"
                " WHERE onboarding_id = $onboarding AND session_date <= $through"
                " AND listing_id IN (SELECT listing_id FROM staged) UNION ALL"
                f" SELECT {_ONBOARDING_BARS} FROM raw_daily_bar_current r"
                " WHERE r.listing_id IN (SELECT listing_id FROM staged)"
                " AND r.session_date <= $through AND NOT EXISTS"
                " (SELECT 1 FROM onboarding_raw_stage s WHERE s.onboarding_id = $onboarding"
                " AND s.listing_id = r.listing_id AND s.provider = r.provider"
                " AND s.session_date = r.session_date) ORDER BY listing_id, session_date",
                params={
                    "onboarding": onboarding_id,
                    "listings": sorted(listing_ids),
                    "through": through,
                },
            ).to_arrow_table()
        return table

    @market_update(lambda self: self)
    def complete_onboarding_audit(
        self,
        manifest: UniverseManifest,
        observations: Sequence[ActionAuditObservation],
        *,
        onboarding_id: str,
    ) -> tuple[ActionAuditReceipt, ...]:
        """Publish staged raw payloads and their audits atomically, several listings in one
        transaction, each payload's counts and each receipt the ones it gets alone
        (``_apply_validated_batches``, ``complete_action_audit``); a refusal refuses the call
        and leaves every stage."""
        listings = [item.listing_id for item in observations]
        with market_snapshots.transaction(self.database, listings) as connection:
            actions: dict[str, list[CorporateActionEvent]] = {}
            with (
                closing(
                    connection.sql(
                        f"SELECT {_ONBOARDING_ACTIONS} FROM onboarding_action_stage"
                        " WHERE onboarding_id = ? AND listing_id IN (SELECT unnest(?::VARCHAR[]))"
                        " ORDER BY listing_id, effective_date, action_kind",
                        params=[onboarding_id, listings],
                    )
                ) as relation,
                relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
            ):
                for action in _read_market_records(reader, lambda row: CorporateActionEvent(*row)):
                    actions.setdefault(action.listing_id, []).append(action)
            # Each payload is published with its own stage's ingestion and observation time
            # (its first session's), all in one apply.
            self._assert_manifest_scope(
                manifest, [*listings, *(a.listing_id for v in actions.values() for a in v)]
            )
            found = connection.execute(
                "SELECT listing_id, arg_min(observed_at, session_date) AS observed_at,"
                " arg_min(ingestion_id, session_date) AS ingestion_id,"
                " min(session_date) AS first, max(session_date) AS last"
                " FROM onboarding_raw_stage WHERE onboarding_id = ?"
                " AND listing_id IN (SELECT unnest(?::VARCHAR[])) GROUP BY listing_id",
                [onboarding_id, listings],
            ).fetchnumpy()
            heads = dict(
                zip(
                    found["listing_id"].tolist(),
                    zip(
                        found["observed_at"].astype("datetime64[us]").tolist(),
                        found["ingestion_id"].tolist(),
                        found["first"].astype("datetime64[D]").tolist(),
                        found["last"].astype("datetime64[D]").tolist(),
                        strict=True,
                    ),
                    strict=True,
                )
            )
            writes = [
                _ValidatedWrite(
                    ingestion_id, (), tuple(actions.get(listing, ())), listing, first, last, seen
                )
                for listing in listings
                if listing in heads
                for seen, ingestion_id, first, last in (heads[listing],)
            ]
            if writes:
                self._apply_validated_table(
                    connection.sql(
                        "SELECT o.item, s.listing_id, s.provider, s.session_date, s.open, s.high,"
                        " s.low, s.close, s.volume,"
                        " s.observed_at FROM onboarding_raw_stage AS s JOIN"
                        " (SELECT unnest($listings::VARCHAR[]) AS listing_id,"
                        " generate_subscripts($listings::VARCHAR[], 1) - 1 AS item) AS o"
                        " USING (listing_id) WHERE s.onboarding_id = $onboarding"
                        " ORDER BY o.item, s.session_date",
                        params={
                            "onboarding": onboarding_id,
                            "listings": [write.listing_id for write in writes],
                        },
                    ).to_arrow_table(),
                    writes,
                    _connection=connection,
                )
            receipts = tuple(
                receipt
                for receipt, _counts in self.complete_action_audit(
                    manifest, *observations, _connection=connection
                )
            )
            for table in ("onboarding_raw_stage", "onboarding_action_stage"):
                connection.execute(
                    f"DELETE FROM {table} WHERE onboarding_id = ?"
                    " AND listing_id IN (SELECT unnest(?::VARCHAR[]))",
                    [onboarding_id, listings],
                )
        return receipts

    @market_update(lambda self: self)
    def apply_validated_batch(
        self,
        manifest: UniverseManifest,
        batch: SanitizedBatch,
        *,
        ingestion_id: str,
        observed_at: datetime,
        _connection: duckdb.DuckDBPyConnection | None = None,
        rebases: Sequence[RawBarRebase] = (),
    ) -> dict[str, int]:
        """Apply a normal, bounded refresh atomically.

        The normal 45-day overlap may add or correct observed action rows, but never retracts an
        action simply absent from a partial refresh: only :meth:`complete_action_audit` may.
        ``_connection`` is the caller's open transaction, which the caller commits.
        """
        return self._apply_validated_batches(
            manifest,
            [(batch, ingestion_id, tuple(rebases))],
            observed_at=observed_at,
            _connection=_connection,
        )[0]

    def _apply_validated_batches(
        self,
        manifest: UniverseManifest,
        writes: Sequence[tuple[SanitizedBatch, str, Sequence[RawBarRebase]]],
        *,
        observed_at: datetime,
        settled: Mapping[str, date] = MappingProxyType({}),
        provisional: Mapping[str, date] = MappingProxyType({}),
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> list[dict[str, int]]:
        """``apply_validated_batch`` of several batches, each of its own listings, in one
        statement set: each batch's counts, ingestion id, rebases and provider attempt are the
        ones it gets alone. `settled` names by listing the newest stored session its source
        settled since, `provisional` the one it has not settled yet."""
        observed_at = _utc_naive(observed_at)
        owner: dict[str, int] = {}
        for index, (batch, _ingestion_id, _rebases) in enumerate(writes):
            self._assert_manifest_scope(
                manifest, (i.listing_id for i in (*batch.bars, *batch.actions))
            )
            if not batch.bars:
                raise ValueError("validated batch must contain at least one raw bar")
            for item in (*batch.bars, *batch.actions):
                if owner.setdefault(item.listing_id, index) != index:
                    raise ValueError("batches written together must name distinct listings")
        tables = []
        for index, (batch, _, _) in enumerate(writes):
            table = (
                raw_bar_columns(batch.bars)
                .append_column("item", pa.repeat(pa.scalar(index, pa.int64()), len(batch.bars)))
                .append_column(
                    "observed_at",
                    pa.repeat(pa.scalar(observed_at, pa.timestamp("us")), len(batch.bars)),
                )
            )
            for name, column in raw_bar_wire_overrides(batch.bars).items():
                table = table.append_column(name, column)
            tables.append(table)
        counts = self._apply_validated_table(
            pa.concat_tables(tables, promote_options="default"),
            [
                _ValidatedWrite(
                    ingestion_id,
                    tuple(rebases),
                    tuple(batch.actions),
                    batch.bars[0].listing_id,
                    min(item.session_date for item in batch.bars),
                    max(item.session_date for item in batch.bars),
                    observed_at,
                    settled.get(batch.bars[0].listing_id),
                )
                for batch, ingestion_id, rebases in writes
            ],
            _connection=_connection,
        )
        self.record_provisional_bars(provisional, observed_at=observed_at, _connection=_connection)
        return counts

    def record_provisional_bars(
        self,
        sessions: Mapping[str, date],
        *,
        observed_at: datetime,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> None:
        """Keep, by listing, the session whose bar this observation wrote before its source
        settled it. The mark ends with the bar: a later bar has another observation time."""
        if not sessions:
            return
        seen = _utc_naive(observed_at)
        with (
            self.database.transaction() if _connection is None else nullcontext(_connection)
        ) as connection:
            connection.execute(
                "INSERT INTO provider_attempt SELECT unnest($1::VARCHAR[]), unnest($2::VARCHAR[]),"
                " NULL, unnest($3::DATE[]), unnest($3::DATE[]), $4, $5 ON CONFLICT DO NOTHING",
                [
                    [f"provisional:{listing}:{day}:{seen}" for listing, day in sessions.items()],
                    list(sessions),
                    list(sessions.values()),
                    PROVISIONAL,
                    seen,
                ],
            )

    def provisional_bars(
        self,
        listing_ids: Sequence[str],
        *,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, date]:
        """The listings whose stored bar of a session is still the provisional one, by session."""
        opened = nullcontext(_connection) if _connection else self._connect(read_only=True)
        with opened as connection:
            rows = connection.execute(
                "SELECT p.listing_id, p.range_start FROM provider_attempt AS p"
                " JOIN raw_daily_bar_current AS b ON b.listing_id = p.listing_id"
                " AND b.session_date = p.range_start AND b.observed_at = p.observed_at"
                " WHERE p.outcome = ? AND p.listing_id IN (SELECT unnest(?::VARCHAR[]))"
                " ORDER BY p.listing_id, p.range_start",
                [PROVISIONAL, list(listing_ids)],
            ).fetchnumpy()
        return dict(
            zip(
                rows["listing_id"].tolist(),
                rows["range_start"].astype("datetime64[D]").tolist(),
                strict=True,
            )
        )

    def bar_read_times(
        self,
        sessions: Mapping[str, date],
        *,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, datetime]:
        """When each listing's stored bar of the named session was first read as it stands."""
        connection = _connection or self._connect(read_only=True)
        try:
            rows = connection.execute(
                "SELECT b.listing_id, b.observed_at FROM raw_daily_bar_current AS b JOIN"
                " (SELECT unnest(?::VARCHAR[]) AS listing_id, unnest(?::DATE[]) AS session_date)"
                " USING (listing_id, session_date)",
                [list(sessions), list(sessions.values())],
            ).fetchnumpy()
        finally:
            if _connection is None:
                connection.close()
        return {
            listing: _utc_aware(seen)
            for listing, seen in zip(
                rows["listing_id"].tolist(),
                rows["observed_at"].astype("datetime64[us]").tolist(),
                strict=True,
            )
        }

    def _apply_validated_table(
        self,
        bar_rows: pa.Table,
        writes: Sequence[_ValidatedWrite],
        *,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> list[dict[str, int]]:
        """``_apply_validated_batches`` over its bars as columns (``item`` names a bar's
        write, ``observed_at`` the bar's naive observation time), each write of its own listings
        and dated by its own time: each write's counts, ingestion id, rebases, revisions, journal
        rows, actions and provider attempt the ones it gets alone."""
        counts = [
            {"inserted": 0, "corrected": 0, "action_inserted": 0, "action_corrected": 0}
            for _write in writes
        ]
        stage_name = "validated_raw_bar_stage"
        times = "validated_write_time"  # each write's item and observation time
        connection = _connection or self._connect()
        try:
            with storage.transaction(connection) if _connection is None else nullcontext():
                connection.register(
                    times,
                    pa.table(
                        {
                            "item": pa.array(range(len(writes)), pa.int64()),
                            "write_observed_at": pa.array(
                                [write.observed_at for write in writes], pa.timestamp("us")
                            ),
                            "settled": pa.array([write.settled for write in writes], pa.date32()),
                        }
                    ),
                )
                with _staged_rows(connection, "unsealed_raw_bar_stage", bar_rows) as source:
                    payload = raw_bar_observation_wire("s", bar_rows.column_names)
                    sealed_bars = sql_row_hashes(
                        connection,
                        f"SELECT s.*, {payload} AS payload_hash FROM {source} s",
                        hashed=("payload_hash",),
                    )
                connection.register(stage_name, sealed_bars)
                changed_counts = connection.execute(
                    f"""
                SELECT
                    s.item,
                    count(*) FILTER (WHERE current.payload_hash IS NULL) AS inserted,
                    count(*) FILTER (
                        WHERE current.payload_hash IS NOT NULL
                          AND current.payload_hash <> s.payload_hash
                    ) AS corrected
                FROM {stage_name} AS s
                LEFT JOIN raw_daily_bar_current AS current
                  ON current.listing_id = s.listing_id
                 AND current.provider = s.provider
                 AND current.session_date = s.session_date
                GROUP BY s.item
                """
                ).fetchnumpy()
                for index, inserted, corrected in zip(
                    changed_counts["item"],
                    changed_counts["inserted"],
                    changed_counts["corrected"],
                    strict=True,
                ):
                    counts[index]["inserted"] = int(inserted)
                    counts[index]["corrected"] = int(corrected)
                corrections = None
                if any(count["corrected"] for count in counts):
                    changed, parameters = unrebased(
                        connection,
                        f"""
                    SELECT
                        s.item, s.listing_id, s.provider, s.session_date,
                        current.payload_hash AS prior_hash,
                        s.payload_hash AS next_hash
                    FROM {stage_name} AS s
                    JOIN raw_daily_bar_current AS current
                      ON current.listing_id = s.listing_id
                     AND current.provider = s.provider
                     AND current.session_date = s.session_date
                    WHERE current.payload_hash <> s.payload_hash
                    """,
                        (
                            (index, write.rebases, write.ingestion_id)
                            for index, write in enumerate(writes)
                            if counts[index]["corrected"]
                        ),
                    )
                    name = "unrebased_raw_bar_stage"
                    connection.execute(
                        f"CREATE TEMP TABLE {name} AS {changed}", parameters
                    ).complete()
                    try:
                        if parameters:
                            for count in counts:
                                count["corrected"] = 0
                            admitted = connection.execute(
                                f"SELECT item, count(*) AS corrected FROM {name} GROUP BY item"
                            ).fetchnumpy()
                            for index, corrected in zip(
                                admitted["item"], admitted["corrected"], strict=True
                            ):
                                counts[index]["corrected"] = int(corrected)
                        revisions = "unrebased_raw_bar_revisions"  # each id, hashed once
                        connection.register(
                            revisions,
                            sql_row_hashes(
                                connection,
                                f"SELECT {raw_bar_revision_wire('changed')} AS revision_id, item,"
                                " listing_id, provider, session_date, prior_hash, next_hash"
                                f" FROM {name} AS changed",
                                hashed=("revision_id",),
                            ),
                        )
                        with closing(
                            connection.sql(
                                f"""
                                INSERT INTO bar_revision (
                                    revision_id, listing_id, provider, session_date,
                                    prior_payload_hash, next_payload_hash, observed_at, reason
                                )
                                SELECT revision_id,
                                       listing_id, provider, session_date, prior_hash, next_hash,
                                       write_observed_at,
                                       CASE WHEN session_date = settled THEN '{SETTLED_BAR}'
                                            ELSE 'provider_fact_correction' END
                                FROM {revisions} JOIN {times} USING (item)
                                ORDER BY item, listing_id, provider, session_date
                                ON CONFLICT DO NOTHING
                                RETURNING revision_id, observed_at
                                """
                            )
                        ) as inserted:
                            corrections = appended = inserted.to_arrow_table()
                        if appended.num_rows < sum(count["corrected"] for count in counts):
                            # A correction repeated after its revert takes its journal seq after
                            # the appended revisions' and before the keys': theirs go first, alone.
                            record_revisions(
                                connection,
                                "bars",
                                appended.column("revision_id"),
                                appended.column("observed_at"),
                            )
                            corrections = None
                            with _staged_rows(
                                connection,
                                "new_bar_revisions",
                                {"revision_id": appended.column("revision_id")},
                            ) as written:
                                _record_reapplications(
                                    connection,
                                    "bar_revision",
                                    f"SELECT revision_id FROM {revisions}"
                                    f" ANTI JOIN {written} USING (revision_id)",
                                    [],
                                )
                    finally:
                        with suppress(duckdb.Error):
                            connection.unregister("unrebased_raw_bar_revisions")
                        with suppress(duckdb.Error):
                            connection.execute(f"DROP TABLE {name}").complete()
                changed_raw = (
                    f"SELECT s.* EXCLUDE (item) FROM {stage_name} AS s"
                    " LEFT JOIN raw_daily_bar_current AS current"
                    " USING (listing_id, provider, session_date)"
                    " WHERE current.payload_hash IS DISTINCT FROM s.payload_hash"
                )
                record_delta(
                    connection,
                    "bars",
                    "SELECT s.listing_id, s.provider, s.session_date,"
                    f" w.write_observed_at AS observed_at FROM {stage_name} AS s"
                    f" JOIN {times} AS w USING (item)"
                    " LEFT JOIN raw_daily_bar_current AS current"
                    " USING (listing_id, provider, session_date)"
                    " WHERE current.payload_hash IS DISTINCT FROM s.payload_hash",
                    "session_date",
                    None,
                    row_key="''",
                    revisions=corrections,
                )
                target = market_snapshots.pending_table(self.path, "raw_daily_bar_current")
                connection.execute(
                    f"""
                MERGE INTO {target} AS current
                USING ({changed_raw}) AS staged
                   ON current.listing_id = staged.listing_id
                  AND current.provider = staged.provider
                  AND current.session_date = staged.session_date
                WHEN MATCHED AND current.payload_hash <> staged.payload_hash THEN
                    UPDATE SET
                        open = staged.open,
                        high = staged.high,
                        low = staged.low,
                        close = staged.close,
                        volume = staged.volume,
                        payload_hash = staged.payload_hash,
                        observed_at = staged.observed_at
                WHEN NOT MATCHED THEN
                    INSERT (
                        listing_id, provider, session_date, open, high, low, close, volume,
                        payload_hash, observed_at
                    ) VALUES (
                        staged.listing_id, staged.provider, staged.session_date,
                        staged.open, staged.high, staged.low, staged.close, staged.volume,
                        staged.payload_hash, staged.observed_at
                    )
                """
                )
                connection.execute(
                    f"""
                INSERT INTO data_quality
                SELECT
                    listing_id,
                    max(session_date),
                    'READY',
                    'validated raw payload',
                    max(observed_at)
                FROM {stage_name}
                GROUP BY listing_id
                ON CONFLICT (listing_id) DO UPDATE SET
                    latest_session = greatest(
                        data_quality.latest_session, excluded.latest_session
                    ),
                    quality_state = 'READY',
                    summary = excluded.summary,
                    updated_at = excluded.updated_at
                """
                )
                owner = {
                    action.listing_id: index
                    for index, write in enumerate(writes)
                    for action in write.actions
                }
                for listing, (inserted, corrected) in self._upsert_actions_by_listing(
                    connection,
                    [action for write in writes for action in write.actions],
                    observed_at={
                        action.listing_id: write.observed_at
                        for write in writes
                        for action in write.actions
                    },
                ).items():
                    counts[owner[listing]]["action_inserted"] += inserted
                    counts[owner[listing]]["action_corrected"] += corrected
                ids = [write.ingestion_id for write in writes]
                listings = [write.listing_id for write in writes]
                starts = [write.first_session for write in writes]
                ends = [write.last_session for write in writes]
                connection.execute(
                    """
                INSERT INTO provider_attempt
                SELECT unnest(?::VARCHAR[]), unnest(?::VARCHAR[]), NULL, unnest(?::DATE[]),
                       unnest(?::DATE[]), 'SUCCESS', unnest(?::TIMESTAMP[])
                ON CONFLICT (attempt_id) DO NOTHING
                """,
                    [ids, listings, starts, ends, [write.observed_at for write in writes]],
                )
            return counts
        finally:
            with suppress(duckdb.Error):
                connection.unregister(stage_name)
            with suppress(duckdb.Error):
                connection.unregister(times)
            if _connection is None:
                connection.close()

    def _mapping_revision(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        listing_id: str,
        provider: str,
        as_of_session: date,
        tables: Mapping[str, str] = world_reads.WORKSPACE,
    ) -> str:
        """Read one listing/provider's mapping lineage for its canonical revision."""
        rows = connection.execute(
            f"""
            SELECT provider_symbol, effective_from, effective_to, lifecycle_state
            FROM {tables["mappings"]} WHERE listing_id = ? AND provider = ?
            ORDER BY effective_from
            """,
            [listing_id, provider],
        ).fetchall()
        return self._mapping_digest(listing_id, provider, as_of_session, rows)

    def _mapping_digest(
        self,
        listing_id: str,
        provider: str,
        as_of_session: date,
        rows: Sequence[tuple[Any, ...]],
    ) -> str:
        return stage_digest(
            (self.path, "mapping", listing_id, provider, as_of_session),
            canonical_json(mapping_in_force(rows, as_of_session), ensure_ascii=False),
            _hash_evidence_wire,
        )

    def _mapping_column_digest(
        self,
        listing_id: str,
        provider: str,
        as_of_session: date,
        batches: Sequence[pa.RecordBatch],
    ) -> str:
        if not batches:
            raise ValueError("listing has no provider symbol mapping")
        table = pa.Table.from_batches(batches).select(_MAPPING_EVIDENCE_COLUMNS)
        active = table.filter(_mapping_in_force(table, as_of_session))
        return stage_digest(
            (self.path, "mapping", listing_id, provider, as_of_session),
            canonical_utf8_row_list_wire(active if active.num_rows else table).decode(),
            _hash_evidence_wire,
        )

    def provider_mapping_revision(
        self, *, listing_id: str, provider: str, as_of_session: date
    ) -> str:
        """Return one listing's provider-mapping identity at a session."""
        return self.provider_mapping_revisions(
            (listing_id,), provider=provider, as_of_session=as_of_session
        )[listing_id]

    def provider_mapping_revisions(
        self,
        listing_ids: tuple[str, ...],
        *,
        provider: str,
        as_of_session: date,
    ) -> dict[str, str]:
        """Resolve current mapping identities for many listings in one read."""
        ordered_ids = tuple(sorted(set(listing_ids)))
        if not ordered_ids:
            return {}
        placeholders = ",".join("?" for _ in ordered_ids)
        connection = self._connect(read_only=True)
        try:
            batches = _market_evidence_batches(
                connection,
                f"""
                SELECT listing_id, provider_symbol, effective_from, effective_to,
                       lifecycle_state
                FROM provider_symbol_mapping
                WHERE provider = ? AND listing_id IN ({placeholders})
                ORDER BY listing_id, effective_from
                """,
                [provider, *ordered_ids],
            )
        finally:
            connection.close()
        if any(not batches.get(listing_id) for listing_id in ordered_ids):
            raise ValueError("listing has no provider symbol mapping")
        # Every listing's mapping in one table and one encoding pass: each listing's wire is the
        # one `_mapping_column_digest` writes, its rows in force at the session or else all.
        table = pa.Table.from_batches(
            [batch for listing_id in ordered_ids for batch in batches[listing_id]]
        ).select(_MAPPING_EVIDENCE_COLUMNS)
        counts = [sum(b.num_rows for b in batches[listing_id]) for listing_id in ordered_ids]
        in_force = _mapping_in_force(table, as_of_session).to_numpy(zero_copy_only=False)
        keep = np.ones(table.num_rows, dtype=bool)
        kept: list[int] = []
        start = 0
        for count in counts:
            rows = in_force[start : start + count]
            if rows.any():
                keep[start : start + count] = rows
            kept.append(int(keep[start : start + count].sum()))
            start += count
        wires = canonical_utf8_row_list_wires(table.filter(pa.array(keep)), kept)
        return {
            listing_id: stage_digest(
                (self.path, "mapping", listing_id, provider, as_of_session),
                wire.decode(),
                _hash_evidence_wire,
            )
            for listing_id, wire in zip(ordered_ids, wires, strict=True)
        }

    def historical_revision_since(
        self,
        *,
        listing_id: str,
        provider: str,
        observed_after: datetime,
        before_session: date,
    ) -> date | None:
        """Return the earliest newly observed correction outside the rolling window."""
        connection = self._connect(read_only=True)
        try:
            row = storage.first(
                connection.execute(
                    """
                SELECT min(affected_session) FROM (
                    SELECT session_date AS affected_session FROM bar_revision
                    WHERE listing_id = ? AND provider = ? AND observed_at > ?
                      AND session_date < ?
                    UNION ALL
                    SELECT effective_date AS affected_session
                    FROM corporate_action_revision
                    WHERE listing_id = ? AND provider = ? AND observed_at > ?
                      AND effective_date < ?
                )
                """,
                    [
                        listing_id,
                        provider,
                        _utc_naive(observed_after),
                        before_session,
                        listing_id,
                        provider,
                        _utc_naive(observed_after),
                        before_session,
                    ],
                )
            )
        finally:
            connection.close()
        return row[0] if row is not None else None

    def historical_revisions_since(
        self,
        observed_after_by_listing: Mapping[str, datetime],
        *,
        provider: str,
        before_session: date,
    ) -> dict[str, date]:
        """Resolve old-session corrections for many audit anchors in one scan."""
        anchors = tuple(sorted(observed_after_by_listing.items()))
        if not anchors:
            return {}
        values = ",".join("(?, ?)" for _ in anchors)
        parameters: list[object] = []
        for listing_id, observed_after in anchors:
            parameters.extend((listing_id, _utc_naive(observed_after)))
        parameters.extend((provider, before_session, provider, before_session))
        connection = self._connect(read_only=True)
        try:
            rows = connection.execute(
                f"""
                WITH anchors(listing_id, observed_after) AS (VALUES {values}),
                revisions AS (
                    SELECT revision.listing_id,
                           revision.session_date AS affected_session
                    FROM bar_revision AS revision
                    JOIN anchors USING (listing_id)
                    WHERE revision.provider = ?
                      AND revision.observed_at > anchors.observed_after
                      AND revision.session_date < ?
                    UNION ALL
                    SELECT revision.listing_id,
                           revision.effective_date AS affected_session
                    FROM corporate_action_revision AS revision
                    JOIN anchors USING (listing_id)
                    WHERE revision.provider = ?
                      AND revision.observed_at > anchors.observed_after
                      AND revision.effective_date < ?
                )
                SELECT listing_id, min(affected_session) AS affected
                FROM revisions GROUP BY listing_id
                """,
                parameters,
            ).fetchnumpy()
        finally:
            connection.close()
        return dict(
            zip(
                rows["listing_id"].tolist(),
                rows["affected"].astype("datetime64[D]").tolist(),
                strict=True,
            )
        )

    def _raw_evidence_hash(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        listing_id: str,
        provider: str,
        history_start: date,
        history_end: date,
        tables: Mapping[str, str] = world_reads.WORKSPACE,
    ) -> str:
        return self._raw_evidence_hashes(
            connection, {listing_id: (provider, history_start, history_end)}, tables
        )[listing_id]

    def _raw_evidence_hashes(
        self,
        connection: duckdb.DuckDBPyConnection,
        ranges: Mapping[str, tuple[str, date, date]],
        tables: Mapping[str, str] = world_reads.WORKSPACE,
        *,
        sessions: dict[str, set[date]] | None = None,
        audit: _RawAuditAccess | None = None,
    ) -> dict[str, str]:
        """Each listing's raw-evidence hash over its own provider and sessions, read once.

        A listing's current payload hashes and bar revisions in its range, by session (and
        revisions by observation), under one provider: the evidence an action audit and a
        Feature write bind. ``ranges`` maps a listing to its provider and first and last session.
        A stage reuses a digest while the original canonical bytes still match: it keeps the
        wires it built, within its one byte bound (`ScopedStageDigests.wires`), and a call holds
        at most that bound of wires itself; a wire past it streams into BLAKE3 instead.
        A preparation audit can also carry the digest with the writer's exact ordered
        payload references and correction evidence in the Task holder. The next stage
        uses that same projection to compare the references before encoding any JSON.
        When sessions is supplied, return the observed dates there from the same bar rows.
        """
        if not ranges:
            return {}
        scope = sorted(ranges)
        low = min(start for _provider, start, _end in ranges.values())
        high = max(end for _provider, _start, end in ranges.values())
        reads = (
            (
                f"""
                SELECT listing_id, provider, session_date, payload_hash FROM {tables["bars"]}
                WHERE listing_id IN (SELECT unnest(?::VARCHAR[])) AND session_date BETWEEN ? AND ?
                ORDER BY listing_id, session_date
                """,
                b'],"revisions":[',
                sessions,
            ),
            (
                f"""
                SELECT listing_id, provider, session_date, prior_payload_hash, next_payload_hash,
                       observed_at
                FROM {tables["bar_revisions"]}
                WHERE listing_id IN (SELECT unnest(?::VARCHAR[])) AND session_date BETWEEN ? AND ?
                ORDER BY listing_id, session_date, observed_at
                """,
                b"]}",
                None,
            ),
        )
        carried = _held_raw_audit_digests(audit)
        result: dict[str, str] = {}
        projected: dict[str, _RawAuditRefs] = {}
        if sessions is not None:
            sessions.update((listing, set()) for listing in scope)
        if carried is not None:
            current = _market_evidence_batches(connection, reads[0][0], [scope, low, high])
            revisions = _market_evidence_batches(connection, reads[1][0], [scope, low, high])
            result, projected = _project_raw_audit(
                self.path, carried, ranges, current, revisions, sessions
            )
            scope = list(projected)

        prefix = b'{"current":['
        stage = open_stage_digests()
        kept = stage.wires if isinstance(stage, ScopedStageDigests) else None
        wires: dict[str, bytearray] = {}
        held = [0]  # this call's wire bytes, admitted within the stage's bound
        for listing in scope if kept is not None else ():
            if held[0] + len(prefix) > STAGE_WIRE_BYTES:
                break
            wires[listing] = bytearray(prefix)
            held[0] += len(prefix)
        digests = {listing: identity_blake3(prefix) for listing in scope if listing not in wires}

        def append(listing: str, piece: bytes) -> None:
            wire = wires.get(listing)
            if wire is not None:
                if held[0] + len(piece) <= STAGE_WIRE_BYTES:
                    wire.extend(piece)
                    held[0] += len(piece)
                    return
                held[0] -= len(wire)
                digests[listing] = identity_blake3(wires.pop(listing))
            digests[listing].update(piece)

        def reused(listing: str) -> str:
            # The finished wire leaves the call whole: compared in place, and kept as the
            # same buffer, never copied.
            slot = (self.path, "raw", listing, *ranges[listing])
            wire = wires.pop(listing)
            return stage_digest(slot, wire, blake3_digest, retain_wire=True)

        def append_rows(listing: str, matched: list[tuple[Any, ...]]) -> None:
            # The hash already owns each array's brackets.
            append(listing, canonical_json(matched, ensure_ascii=False)[1:-1].encode("utf-8"))

        def fold(index: int) -> None:
            """Append each listing's rows of one of the two reads, current bars or revisions:
            one statement for every listing."""
            query, suffix, observed_sessions = reads[index]
            if carried is None:
                cursor = connection.execute(query, [scope, low, high])
                rows = chain.from_iterable(
                    iter(functools.partial(cursor.fetchmany, _RAW_BAR_READ_ROWS), [])
                )
                for listing, group in groupby(rows, key=lambda row: row[0]):
                    selected, start, end = ranges[listing]
                    matched = [
                        tuple(row)
                        for _, provider, *row in group
                        if provider == selected and start <= row[0] <= end
                    ]
                    if observed_sessions is not None:
                        observed_sessions[listing].update(day for day, _ in matched)
                    append_rows(listing, matched)
            else:
                for listing, refs in projected.items():
                    table = refs[index]
                    if table is not None:
                        append_rows(listing, list(_read_market_records(table.to_batches(), tuple)))
            for listing in scope:
                append(listing, suffix)

        fold(0)  # the current bars, then their revisions
        fold(1)
        for listing in scope:
            digest = (
                reused(listing)
                if kept is not None and listing in wires
                else tagged_blake3(digests[listing])
            )
            result[listing] = digest
            if carried is not None and audit == "record":
                carried[self.path, listing, *ranges[listing]] = projected[listing], digest
        return {listing: result[listing] for listing in sorted(ranges)}

    def _action_evidence_hash(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        listing_id: str,
        provider: str,
        tables: Mapping[str, str] = world_reads.WORKSPACE,
    ) -> str:
        """Read one listing/provider's current and revised action rows for its canonical digest."""
        current = connection.execute(
            f"""
            SELECT effective_date, action_kind, payload_hash, status
            FROM {tables["action_evidence"]} WHERE listing_id = ? AND provider = ?
            ORDER BY effective_date, action_kind
            """,
            [listing_id, provider],
        ).fetchall()
        revisions = connection.execute(
            f"""
            SELECT effective_date, action_kind, revision_kind, prior_payload_hash, next_payload_hash
            FROM {tables["action_revisions"]} WHERE listing_id = ? AND provider = ?
            ORDER BY effective_date, action_kind, revision_id
            """,
            [listing_id, provider],
        ).fetchall()
        return self._action_evidence_digest(
            listing_id,
            provider,
            canonical_json(current, ensure_ascii=False),
            canonical_json(revisions, ensure_ascii=False),
        )

    def _action_evidence_digest(
        self,
        listing_id: str,
        provider: str,
        current: str,
        revisions: str,
    ) -> str:
        return stage_digest(
            (self.path, "actions", listing_id, provider),
            f'{{"current":{current},"revisions":{revisions}}}',
            _hash_evidence_wire,
        )

    @staticmethod
    def _adjusted_year_digests(values: AdjustedHistory) -> dict[int, str]:
        """Hash the recorded ordered ``[session, close]`` JSON pairs for each calendar year."""
        if not values:
            return {}
        days = pa.array(values.sessions, pa.date32())
        years = pc.year(days).to_numpy()
        pairs = pc.binary_join_element_wise(
            '["',
            pc.cast(days, pa.string()),
            '",',
            float64_json_values(pa.array(values.closes, pa.float64())),
            "]",
            "",
        )
        boundaries = np.r_[0, np.flatnonzero(years[1:] != years[:-1]) + 1, len(years)]
        wires = pc.binary_join(
            pa.ListArray.from_arrays(pa.array(boundaries, type=pa.int32()), pairs), ","
        )
        digests = utf8_value_hashes(pc.binary_join_element_wise("[", wires, "]", ""))
        by_year: dict[int, str] = {}
        for year, digest in zip(years[boundaries[:-1]], digests, strict=True):
            assert digest is not None
            by_year[int(year)] = digest
        return by_year

    @staticmethod
    def _provider_adjusted_series_hash(
        years: Mapping[int, str], held: Mapping[int, str] | None = None
    ) -> str:
        """A series' digest over its calendar years' digests (`_adjusted_year_digests`), in
        order (year blocks).

        `held` gives the digests of closed years whose values are not in `years` (their facts).
        """
        return _canonical_hash(sorted({**(held or {}), **years}.items()))

    _provider_adjusted_return_changes = staticmethod(adjusted_return_changes)

    def _reconcile_provider_adjusted_series(
        self,
        connection: duckdb.DuckDBPyConnection,
        refreshes: Sequence[_AdjustedRefresh],
        *,
        observed_at: datetime,
    ) -> list[tuple[ProviderAdjustedSeriesRevision, ActionAuditReceipt]]:
        """Write refreshes of listings' adjusted series, observed at `observed_at`, and record
        their revisions, in order.

        A rolling refresh reads the stored series from its scope's year: each earlier one is held
        by its fact (`ADJUSTED_YEAR`), or the whole series is read. Every closed year it read is
        recorded as it leaves it; a full refresh forgets every year of the series it replaces.
        Each read and each write is one statement for all the refreshes; each refresh's revision
        and receipt are the ones it alone gets, since no two share a listing's rows.
        """
        ordered = []
        for refresh in refreshes:
            points = tuple(sorted(refresh.points, key=lambda item: item.session_date))
            if not points or len({item.session_date for item in points}) != len(points):
                raise ValueError("provider adjusted series must be non-empty and session-unique")
            if any(
                item.listing_id != refresh.listing_id
                or item.provider != refresh.provider
                or not refresh.scope_start <= item.session_date <= refresh.scope_end
                or not math.isfinite(item.adjusted_close)
                or item.adjusted_close <= 0.0
                for item in points
            ):
                raise ValueError("provider adjusted series is outside its declared scope")
            ordered.append(points)
        keys = [(refresh.listing_id, refresh.provider) for refresh in refreshes]
        scopes = [_adjusted_scope(*key) for key in keys]
        epoch = self.database.seal_epoch()
        # A rolling refresh's years from its series' first, the written years too, so a fact
        # this refresh does not renew can be ended.
        rolling = {
            scope: range(earliest.year, refresh.scope_end.year + 1)
            for scope, refresh in zip(scopes, refreshes, strict=True)
            if not refresh.full_history and (earliest := refresh.earliest_session) is not None
        }
        facts = year_facts_by_scope(
            connection, kind=ADJUSTED_YEAR, basis=_ADJUSTED_YEAR_BASIS, epoch=epoch, wanted=rolling
        )
        helds: list[dict[int, str]] = []
        for scope, refresh in zip(scopes, refreshes, strict=True):
            held: dict[int, str] = {}
            if scope in rolling:
                closed = range(rolling[scope].start, refresh.scope_start.year)
                if all(year in facts[scope] for year in closed):
                    held = {year: facts[scope][year] for year in closed}
            helds.append(held)

        def stored(
            starts: Mapping[tuple[str, str], date],
        ) -> dict[tuple[str, str], list[pa.RecordBatch]]:
            if not starts:
                return {}
            batches = _market_evidence_batches(
                connection,
                """
                SELECT bounds.item, current.session_date, current.adjusted_close
                FROM provider_adjusted_close_current AS current
                JOIN (
                    SELECT unnest(?::BIGINT[]) AS item,
                           unnest(?::VARCHAR[]) AS listing_id,
                           unnest(?::VARCHAR[]) AS provider, unnest(?::DATE[]) AS start_date
                ) AS bounds
                  ON current.listing_id = bounds.listing_id
                 AND current.provider = bounds.provider
                 AND current.session_date >= bounds.start_date
                ORDER BY bounds.item, current.session_date
                """,
                [
                    list(range(len(starts))),
                    [key[0] for key in starts],
                    [key[1] for key in starts],
                    list(starts.values()),
                ],
            )
            return {key: batches.get(str(index), []) for index, key in enumerate(starts)}

        priors = stored(
            {
                key: date(refresh.scope_start.year, 1, 1) if held else date.min
                for key, refresh, held in zip(keys, refreshes, helds, strict=True)
            }
        )
        # A refresh whose first return reads the session before it, in a closed year.
        whole = [
            index
            for index, (key, points) in enumerate(zip(keys, ordered, strict=True))
            if helds[index]
            and (not priors[key] or priors[key][0].column(1)[0].as_py() >= points[0].session_date)
        ]
        for index in whole:
            helds[index] = {}
        priors |= stored({keys[index]: date.min for index in whole})

        made_all: list[tuple[ProviderAdjustedSeriesRevision, ActionAuditReceipt]] = []
        forgotten: list[tuple[str, int]] = []
        renewed_by_scope: dict[str, dict[int, str]] = {}
        stages: list[pa.Table] = []
        revisions: list[ProviderAdjustedSeriesRevision] = []

        def reconcile(
            refresh: _AdjustedRefresh,
            points: tuple[ProviderAdjustedClosePoint, ...],
            scope: str,
            key: tuple[str, str],
            held: dict[int, str],
        ) -> None:
            listing_id, provider = key
            scope_start, scope_end = refresh.scope_start, refresh.scope_end
            full_history = refresh.full_history
            saved = priors.pop(key)
            prior = _stored_history(saved)
            observed = AdjustedHistory(
                np.array([point.session_date for point in points], "datetime64[D]"),
                np.fromiter((point.adjusted_close for point in points), np.float64, len(points)),
            )
            first, end = np.datetime64(scope_start, "D"), np.datetime64(scope_end, "D")
            previously_covered = prior.sessions[
                np.searchsorted(prior.sessions, first) : np.searchsorted(
                    prior.sessions, end, side="right"
                )
            ]
            if not np.all(np.isin(previously_covered, observed.sessions, assume_unique=True)):
                raise ActionAuditScopeInsufficient(
                    "provider adjusted refresh omitted a canonical session"
                )
            added_sessions = np.setdiff1d(observed.sessions, prior.sessions, assume_unique=True)
            adds_after_prior = bool(
                prior and len(added_sessions) and added_sessions[0] > prior.sessions[-1]
            )
            if full_history and prior and len(added_sessions) and not adds_after_prior:
                raise ValueError("full provider adjusted series changed its historical session set")
            # A row its source settled since is no evidence of the series' scale: the rest is
            # compared, and the settled close is written as a new session's.
            held_closes = prior
            if refresh.settled is not None:
                held_closes = prior.take(prior.sessions != np.datetime64(refresh.settled, "D"))
            factor = (
                tail_rescale(held_closes, observed, refresh.tolerance, refresh.implied)
                if held_closes and not full_history and refresh.implied
                else None
            )
            append_scale = (
                refresh.append_scale(prior, observed)
                if factor is None
                and refresh.append_scale is not None
                and not full_history
                and adds_after_prior
                else None
            )
            if append_scale is not None:
                new = observed.take(observed.sessions > prior.sessions[-1])
                observed = AdjustedHistory(new.sessions, new.closes / append_scale)
                next_values = prior.overlay(observed)
                disclosed = {"tail_append": True, "provider_append_scale": append_scale}
            elif factor is not None:
                # A new dividend's rescale of the whole stored series is the store's own: its
                # closed years too are read and rewritten, and no fetch or audit is asked.
                if held:
                    held, saved = {}, stored({key: date.min})[key]
                    prior = held_closes = _stored_history(saved)
                    if refresh.settled is not None:
                        held_closes = prior.take(
                            prior.sessions != np.datetime64(refresh.settled, "D")
                        )
                observed, next_values, disclosed = rescaled(
                    held_closes, observed, factor, refresh.tolerance
                )
            else:
                observed, next_values, disclosed = standing(
                    held_closes,
                    observed,
                    refresh.tolerance,
                    replaces=full_history,
                    actions=refresh.actions,
                )
            prior_years = self._adjusted_year_digests(prior)
            prior_hash = (
                self._provider_adjusted_series_hash(prior_years, held) if prior or held else None
            )
            next_years = self._adjusted_year_digests(next_values)
            next_hash = self._provider_adjusted_series_hash(next_years, held)
            shared, old_at, new_at = np.intersect1d(
                prior.sessions, observed.sessions, assume_unique=True, return_indices=True
            )
            changed_values = (
                len(observed)
                - len(shared)
                + int(np.count_nonzero(prior.closes[old_at] != observed.closes[new_at]))
            )
            if full_history:
                forgotten.extend((scope, year) for year in prior_years)
            session_set_changed = bool(prior or held) and not np.array_equal(
                prior.sessions, next_values.sessions
            )
            if (
                adds_after_prior
                and not disclosed
                and changed_values == len(added_sessions)
                and np.isin(prior.sessions, next_values.sessions, assume_unique=True).all()
            ):
                disclosed["tail_append"] = True
            return_changes = (
                adjusted_return_changes(
                    prior,
                    next_values,
                    refresh.tolerance,
                    refreshed_from=None if full_history or not observed else observed.sessions[0],
                )
                if prior
                else ()
            )
            uniform_rescale = (
                bool(changed_values) and not return_changes and not session_set_changed
            )
            if observed:
                stages.append(adjusted_stage(listing_id, provider, observed, observed_at))
            made = refresh.receipt(
                adjusted=next_values.take(
                    slice(
                        np.searchsorted(next_values.sessions, first),
                        np.searchsorted(next_values.sessions, end, side="right"),
                    )
                )
            )
            # The closed years this refresh read, as it leaves them, are held for the next one; a
            # written year's fact it does not renew ends.
            renewed = closed_years(next_years, scope_end)
            renewed_by_scope[scope] = renewed
            forgotten.extend(
                (scope, int(year))
                for year in np.unique(pc.year(pa.array(observed.sessions, pa.date32())).to_numpy())
                if year in facts.get(scope, {}) and year not in renewed
            )
            revision = ProviderAdjustedSeriesRevision(
                receipt_hash="",
                listing_id=listing_id,
                provider=provider,
                prior_series_hash=prior_hash,
                next_series_hash=next_hash,
                scope_start=scope_start,
                scope_end=scope_end,
                full_history=full_history,
                changed_value_count=changed_values,
                changed_return_sessions=return_changes,
                session_set_changed=session_set_changed,
                uniform_rescale=uniform_rescale,
                source_receipt_hash=made.receipt_hash,
                observed_at=_utc_aware(observed_at),
                disclosed=disclosed,
            )
            revision = replace(revision, receipt_hash=revision.hashed())
            if prior_hash != next_hash:
                revisions.append(revision)
            made_all.append((revision, made))

        insufficient: list[tuple[str, ActionAuditScopeInsufficient]] = []
        for each in zip(refreshes, ordered, scopes, keys, helds, strict=True):
            try:
                reconcile(*each)
            except ActionAuditScopeInsufficient as error:  # the others may name themselves too
                insufficient.append((each[0].listing_id, error))
        if insufficient:  # refused before the series' first write
            refusal = insufficient[0][1]
            refusal.listings = tuple(listing for listing, _error in insufficient)
            raise refusal
        if stages:
            connection.register("provider_adjusted_close_stage", pa.concat_tables(stages))
            # Only a changed or new close is written, and journaled: one the provider sent again
            # unchanged keeps the time it was first observed, as a raw bar does. The changed
            # closes are found, and so hashed, once for both.
            try:
                connection.register(
                    "provider_adjusted_close_hashed",
                    sql_row_hashes(
                        connection,
                        f"SELECT *, {adjusted_close_observation_wire('a')} AS payload_hash"
                        " FROM provider_adjusted_close_stage AS a",
                        hashed=("payload_hash",),
                    ),
                )
                connection.register(
                    "provider_adjusted_close_changed",
                    connection.sql(
                        "SELECT s.* FROM provider_adjusted_close_hashed AS s"
                        " LEFT JOIN provider_adjusted_close_current AS current"
                        " USING (listing_id, provider, session_date)"
                        " WHERE current.payload_hash IS DISTINCT FROM s.payload_hash"
                    ).to_arrow_table(),
                )
                changed = "SELECT * FROM provider_adjusted_close_changed"
                record_delta(connection, "bars", changed, "session_date", observed_at)
                connection.execute(
                    "INSERT OR REPLACE INTO "
                    + market_snapshots.pending_table(self.path, "provider_adjusted_close_current")
                    + " SELECT listing_id,"
                    " provider, session_date, adjusted_close, payload_hash, updated_at"
                    f" FROM ({changed})"
                )
            finally:
                with suppress(duckdb.Error):
                    connection.unregister("provider_adjusted_close_hashed")
                connection.unregister("provider_adjusted_close_stage")
                connection.unregister("provider_adjusted_close_changed")
        # A full refresh's replaced years and a rolling one's unrenewed years end before the
        # renewed ones are recorded; no ended pair is one a rolling refresh renews.
        forget_year_facts(connection, ADJUSTED_YEAR, pairs=forgotten)
        record_year_facts_by_scope(
            connection,
            kind=ADJUSTED_YEAR,
            basis=_ADJUSTED_YEAR_BASIS,
            epoch=epoch,
            values=renewed_by_scope,
        )
        if record_series_revisions(connection, revisions, observed_at):
            _ensure_market_journal(connection)
            _record_input_revision(connection)
        return made_all

    def provider_adjusted_closes(
        self,
        listing_id: str,
        *,
        through: date,
        start: date | None = None,
        cutoff_us: int = world_reads.LATEST,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> tuple[ProviderAdjustedClosePoint, ...]:
        """Read provider-adjusted closes for one listing within a date range.

        ``_connection`` is the caller's connection: it sees that transaction's own writes.
        """
        return self._adjusted_closes_by_listing(
            {listing_id: start}, through=through, cutoff_us=cutoff_us, _connection=_connection
        )[listing_id]

    def _adjusted_closes_by_listing(
        self,
        starts: Mapping[str, date | None],
        *,
        through: date,
        cutoff_us: int = world_reads.LATEST,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, tuple[ProviderAdjustedClosePoint, ...]]:
        """``provider_adjusted_closes`` of many listings in one read, each from its own start
        (None: its first session) through `through`; a listing without a provider mapping is
        refused as there."""
        scope = list(starts)

        def point(row: tuple[Any, ...]) -> ProviderAdjustedClosePoint | None:
            listing_id, provider, session, close = row
            if provider is None:
                raise ValueError("listing has no provider mapping")
            if session is None:
                return None
            return ProviderAdjustedClosePoint(listing_id, provider, session, float(close))

        points: dict[str, list[ProviderAdjustedClosePoint]] = {each: [] for each in scope}
        with (
            self.market_reads(_connection, cutoff_us=cutoff_us, listings=scope) as (
                connection,
                tables,
            ),
            _market_records(
                connection,
                _adjusted_close_scope(tables)
                + "SELECT * FROM scoped_adjusted ORDER BY listing_id, session_date",
                [scope, scope, [starts[each] or date.min for each in scope], through],
                point,
            ) as records,
        ):
            for item in records:
                if item is not None:
                    points[item.listing_id].append(item)
        return {listing_id: tuple(each) for listing_id, each in points.items()}

    def _adjusted_sessions_by_listing(
        self,
        starts: Mapping[str, date],
        *,
        through: date,
        cutoff_us: int = world_reads.LATEST,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, np.ndarray]:
        """The sorted distinct sessions of those same closes, without fetching their values."""
        scope = list(starts)
        sessions: dict[str, np.ndarray] = {}
        with (
            self.market_reads(_connection, cutoff_us=cutoff_us, listings=scope) as (
                connection,
                tables,
            ),
            closing(
                connection.sql(
                    _adjusted_close_scope(tables)
                    + """
                    SELECT listing_id, provider, list(DISTINCT session_date ORDER BY session_date)
                        FILTER (WHERE session_date IS NOT NULL) AS sessions
                    FROM scoped_adjusted GROUP BY listing_id, provider ORDER BY listing_id
                    """,
                    params=[scope, scope, list(starts.values()), through],
                )
            ) as relation,
            relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
        ):
            for batch in reader:
                if batch.column("provider").null_count:
                    raise ValueError("listing has no provider mapping")
                dates = cast(pa.ListArray, batch.column("sessions"))
                offsets = dates.offsets.to_numpy()
                days = dates.values.to_numpy(zero_copy_only=False)
                for listing_id, (first, last) in zip(
                    batch.column("listing_id").to_numpy(zero_copy_only=False),
                    pairwise(offsets),
                    strict=True,
                ):
                    sessions[listing_id] = days[first:last]
        return sessions

    def provider_adjusted_revision(
        self, source_receipt_hash: str, *, _connection: duckdb.DuckDBPyConnection | None = None
    ) -> ProviderAdjustedSeriesRevision | None:
        """Read a series revision linked to one source receipt, if present.

        ``_connection`` is the caller's connection: it sees that transaction's own writes.
        """
        return self._adjusted_revisions((source_receipt_hash,), _connection=_connection)[
            source_receipt_hash
        ]

    def _adjusted_revisions(
        self,
        source_receipt_hashes: Sequence[str],
        *,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, ProviderAdjustedSeriesRevision | None]:
        """``provider_adjusted_revision`` of many source receipts in one read."""
        wanted = list(dict.fromkeys(source_receipt_hashes))
        connection = _connection or self._connect(read_only=True)
        try:
            with (
                closing(
                    connection.sql(
                        f"""
                SELECT {_REVISION_COLUMNS}
                FROM provider_adjusted_series_revision
                WHERE source_receipt_hash IN (SELECT unnest(?::VARCHAR[]))
                QUALIFY row_number() OVER (
                    PARTITION BY source_receipt_hash ORDER BY observed_at DESC
                ) = 1
                """,
                        params=[wanted],
                    )
                ) as relation,
                relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
            ):
                found: dict[str, ProviderAdjustedSeriesRevision | None] = dict.fromkeys(wanted)
                for revision in _read_market_records(reader, ProviderAdjustedSeriesRevision.read):
                    found[revision.source_receipt_hash] = revision
                return found
        finally:
            if _connection is None:
                connection.close()

    def provider_adjusted_semantic_ledger(
        self,
    ) -> tuple[ProviderAdjustedSeriesRevision, ...]:
        """Return the monotonic semantic revision ledger for frozen-label preparation."""
        with (
            self._connect(read_only=True) as connection,
            closing(
                connection.sql(
                    f"""
                SELECT {_REVISION_COLUMNS}
                FROM provider_adjusted_series_revision
                ORDER BY observed_at, receipt_hash
                """
                )
            ) as relation,
            relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
        ):
            return tuple(_read_market_records(reader, ProviderAdjustedSeriesRevision.read))

    def provider_adjusted_semantic_deltas_since(
        self,
        manifest: UniverseManifest,
        *,
        observed_after: datetime,
        through: date,
    ) -> tuple[ProviderAdjustedSeriesRevision, ...]:
        """Return manifest-scoped adjusted-return revisions after a verified panel prefix."""
        columns = ", ".join("revision." + c.strip() for c in _REVISION_COLUMNS.split(","))
        with (
            self._connect(read_only=True) as connection,
            closing(
                connection.sql(
                    f"""
                    SELECT {columns}
                    FROM provider_adjusted_series_revision AS revision
                    JOIN universe_manifest_listing AS member USING (listing_id)
                    WHERE member.manifest_id = ? AND revision.provider = ?
                      AND revision.observed_at > ? AND revision.scope_start <= ?
                    ORDER BY revision.observed_at, revision.receipt_hash
                    """,
                    params=[
                        manifest.manifest_id,
                        manifest.profile.provider,
                        _utc_naive(observed_after),
                        through,
                    ],
                )
            ) as relation,
            relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
        ):
            return tuple(
                replace(
                    item,
                    changed_return_sessions=tuple(
                        session for session in item.changed_return_sessions if session <= through
                    ),
                )
                for item in _read_market_records(reader, ProviderAdjustedSeriesRevision.read)
            )

    def raw_bar_semantic_deltas_since(
        self,
        manifest: UniverseManifest,
        *,
        observed_after: datetime,
        through: date,
    ) -> tuple[FeatureSourceDelta, ...]:
        """Return exact corrected raw sessions after a verified panel prefix."""
        after, connection = _utc_naive(observed_after), self._connect(read_only=True)
        try:
            batches = _market_evidence_batches(
                connection,
                """
                SELECT r.listing_id, r.session_date, r.prior_payload_hash, r.next_payload_hash,
                       r.observed_at
                FROM bar_revision AS r
                JOIN universe_manifest_listing AS member USING (listing_id)
                WHERE member.manifest_id = ? AND r.provider = ?
                  AND r.observed_at > ? AND r.session_date <= ?
                ORDER BY r.listing_id, r.session_date, r.observed_at, r.revision_id
                """,
                [manifest.manifest_id, manifest.profile.provider, after, through],
            )
            rebases = ex_date_deltas(connection, manifest, after, through)
        finally:
            connection.close()
        by_listing: dict[str, list[tuple[object, ...]]] = {}
        for row in rebases:
            by_listing.setdefault(str(row[0]), []).append(tuple(row[1:]))
        deltas = []
        for listing_id in sorted(batches.keys() | by_listing.keys()):
            corrected = batches.pop(listing_id, ())
            rebased = by_listing.get(listing_id, [])
            revisions = _evidence_wire(
                corrected,
                ("session_date", "prior_payload_hash", "next_payload_hash", "observed_at"),
            )
            kept_rebases = canonical_json(rebased, ensure_ascii=False)
            body = ",".join(part for part in (revisions[1:-1], kept_rebases[1:-1]) if part)
            sessions = pa.chunked_array(
                [batch.column("session_date") for batch in corrected], type=pa.date32()
            ).to_numpy()
            days = np.union1d(
                sessions, np.array([row[0] for row in rebased], dtype="datetime64[D]")
            )
            listing = canonical_json(listing_id, ensure_ascii=False)
            deltas.append(
                FeatureSourceDelta(
                    listing_id=listing_id,
                    sessions=tuple(days.tolist()),
                    evidence_hash=_hash_evidence_wire(
                        f'{{"kind":"raw_bar_semantic_delta","listing_id":{listing},"revisions":[{body}]}}'
                    ),
                )
            )
        return tuple(deltas)

    def feature_source_appends(
        self,
        manifest: UniverseManifest,
        *,
        catalog_hash: str,
        through: date,
        include_incomplete: bool = False,
    ) -> tuple[FeatureSourceDelta, ...]:
        """Find tail work beyond each listing's materialized Feature prefix.

        Strict callers require both sources. An availability-aware caller may
        schedule incomplete rows, whose evidence retains the absent adjusted
        hash as None. This is invalidation scope, never numerical admission.
        """
        connection = self._connect(read_only=True)
        try:
            batches = _market_evidence_batches(
                connection,
                """
                WITH latest_feature AS (
                    SELECT member.listing_id, max(feature.session_date) AS latest_session
                    FROM universe_manifest_listing AS member
                    LEFT JOIN feature_daily_runtime AS feature
                      ON feature.listing_id = member.listing_id
                     AND feature.catalog_hash = ?
                    WHERE member.manifest_id = ?
                    GROUP BY member.listing_id
                )
                SELECT raw.listing_id, raw.session_date, raw.payload_hash,
                       adjusted.payload_hash AS adjusted_payload_hash
                FROM latest_feature AS latest
                JOIN raw_daily_bar_current AS raw
                  ON raw.listing_id = latest.listing_id AND raw.provider = ?
                LEFT JOIN provider_adjusted_close_current AS adjusted
                  ON adjusted.listing_id = raw.listing_id
                 AND adjusted.provider = raw.provider
                 AND adjusted.session_date = raw.session_date
                WHERE (latest.latest_session IS NULL
                       OR raw.session_date > latest.latest_session)
                  AND raw.session_date <= ?
                ORDER BY raw.listing_id, raw.session_date
                """,
                [catalog_hash, manifest.manifest_id, manifest.profile.provider, through],
            )
        finally:
            connection.close()
        if not include_incomplete and any(
            batch.column("adjusted_payload_hash").null_count
            for listing in batches.values()
            for batch in listing
        ):
            raise ValueError("feature append source is missing provider adjusted close")
        deltas = []
        for listing_id in sorted(batches):
            kept = batches.pop(listing_id)
            source_rows = _evidence_wire(
                kept, ("session_date", "payload_hash", "adjusted_payload_hash")
            )
            days = pa.chunked_array(
                [batch.column("session_date") for batch in kept], type=pa.date32()
            ).to_numpy()
            listing = canonical_json(listing_id, ensure_ascii=False)
            deltas.append(
                FeatureSourceDelta(
                    listing_id=listing_id,
                    sessions=tuple(days.tolist()),
                    evidence_hash=_hash_evidence_wire(
                        f'{{"kind":"feature_source_append","listing_id":{listing},"rows":{source_rows}}}'
                    ),
                )
            )
        return tuple(deltas)

    def verified_feature_source_session_sets(
        self,
        manifest: UniverseManifest,
        *,
        catalog_hash: str,
        through: date,
    ) -> frozenset[str]:
        """Return listings whose source calendar is a verified tail append.

        The already materialized feature rows are the consumed session prefix.
        Raw and provider-adjusted sources must agree exactly, every historical
        source session through the materialized prefix must still have a
        feature row, and no feature row may outlive either source.  Sessions
        beyond the prefix are therefore the only admissible set change.
        """
        connection = self._connect(read_only=True)
        try:
            rows = connection.execute(
                """
                WITH members AS (
                    SELECT listing_id FROM universe_manifest_listing
                    WHERE manifest_id = ?
                ),
                latest_feature AS (
                    SELECT member.listing_id,
                           max(feature.session_date) AS latest_session
                    FROM members AS member
                    LEFT JOIN feature_daily_runtime AS feature
                      ON feature.listing_id = member.listing_id
                     AND feature.catalog_hash = ?
                     AND feature.session_date <= ?
                    GROUP BY member.listing_id
                ), checked AS (
                SELECT member.listing_id,
                       EXISTS (
                           SELECT 1 FROM raw_daily_bar_current AS raw
                           WHERE raw.listing_id = member.listing_id
                             AND raw.provider = ? AND raw.session_date <= ?
                       )
                       AND NOT EXISTS (
                           SELECT 1 FROM raw_daily_bar_current AS raw
                           LEFT JOIN provider_adjusted_close_current AS adjusted
                             ON adjusted.listing_id = raw.listing_id
                            AND adjusted.provider = raw.provider
                            AND adjusted.session_date = raw.session_date
                           LEFT JOIN feature_daily_runtime AS feature
                             ON feature.listing_id = raw.listing_id
                            AND feature.catalog_hash = ?
                            AND feature.session_date = raw.session_date
                           WHERE raw.listing_id = member.listing_id
                             AND raw.provider = ? AND raw.session_date <= ?
                             AND (
                                 adjusted.session_date IS NULL
                                 OR (
                                     latest.latest_session IS NOT NULL
                                     AND raw.session_date <= latest.latest_session
                                     AND feature.session_date IS NULL
                                 )
                             )
                       )
                       AND NOT EXISTS (
                           SELECT 1
                           FROM provider_adjusted_close_current AS adjusted
                           LEFT JOIN raw_daily_bar_current AS raw
                             ON raw.listing_id = adjusted.listing_id
                            AND raw.provider = adjusted.provider
                            AND raw.session_date = adjusted.session_date
                           WHERE adjusted.listing_id = member.listing_id
                             AND adjusted.provider = ?
                             AND adjusted.session_date <= ?
                             AND raw.session_date IS NULL
                       )
                       AND NOT EXISTS (
                           SELECT 1 FROM feature_daily_runtime AS feature
                           LEFT JOIN raw_daily_bar_current AS raw
                             ON raw.listing_id = feature.listing_id
                            AND raw.provider = ?
                            AND raw.session_date = feature.session_date
                           LEFT JOIN provider_adjusted_close_current AS adjusted
                             ON adjusted.listing_id = feature.listing_id
                            AND adjusted.provider = ?
                            AND adjusted.session_date = feature.session_date
                           WHERE feature.listing_id = member.listing_id
                             AND feature.catalog_hash = ?
                             AND feature.session_date <= ?
                             AND (raw.session_date IS NULL
                                  OR adjusted.session_date IS NULL)
                       ) AS verified
                FROM members AS member
                JOIN latest_feature AS latest USING (listing_id)
                )
                SELECT listing_id FROM checked WHERE verified
                """,
                [
                    manifest.manifest_id,
                    catalog_hash,
                    through,
                    manifest.profile.provider,
                    through,
                    catalog_hash,
                    manifest.profile.provider,
                    through,
                    manifest.profile.provider,
                    through,
                    manifest.profile.provider,
                    manifest.profile.provider,
                    catalog_hash,
                    through,
                ],
            ).fetchnumpy()["listing_id"]
        finally:
            connection.close()
        return frozenset(rows.tolist())

    @market_update(lambda self: self)
    def complete_action_audit(
        self,
        manifest: UniverseManifest,
        *observations: ActionAuditObservation,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> tuple[tuple[ActionAuditReceipt, dict[str, int]], ...]:
        """Reconcile provider action observations, one receipt and counts each, in order.

        Missing current actions are ``RETRACTED`` only inside each declared scope; adjusted closes
        stay audit evidence. Each read runs once for all the observations' listings, and each
        receipt is the one its observation alone gets. A refusal refuses the call, and an
        ``ActionAuditScopeInsufficient`` names every listing it is for: the caller rolls back
        and applies those alone. ``_connection`` is the caller's open transaction, which the
        caller commits.
        """
        self._assert_manifest_scope(manifest, [item.listing_id for item in observations])
        if len({item.listing_id for item in observations}) != len(observations):
            raise ValueError("action audit observations must name distinct listings")
        if len({item.observed_at for item in observations}) != 1:
            raise ValueError("action audit observations must share one observation time")
        observations = tuple(
            replace(
                item,
                actions=tuple(item.actions),
                adjusted_closes=tuple(item.adjusted_closes),
                observed_at=_utc_naive(item.observed_at),
            )
            for item in observations
        )
        natural = [audited_natural_keys(item) for item in observations]
        connection = _connection or self._connect()
        try:
            with storage.transaction(connection) if _connection is None else nullcontext():
                observed_at = observations[0].observed_at
                upserted = self._upsert_actions_by_listing(
                    connection,
                    [action for item in observations for action in item.actions],
                    observed_at={item.listing_id: observed_at for item in observations},
                )
                counts = [
                    {
                        "inserted": upserted.get(item.listing_id, (0, 0))[0],
                        "corrected": upserted.get(item.listing_id, (0, 0))[1],
                        "retracted": retracted,
                    }
                    for item, retracted in zip(
                        observations,
                        self._retract_absent_actions(connection, observations, natural),
                        strict=True,
                    )
                ]
                actions, revisions, bars, earliest, mappings, raw_digests = self._audit_reads(
                    connection, observations
                )
                refreshes = []
                for item, count in zip(observations, counts, strict=True):
                    listing = item.listing_id
                    action_rows = actions.pop(listing, ())
                    active = _active_actions(action_rows, listing, item.provider)
                    receipt_for = functools.partial(
                        self._audit_receipt,
                        manifest,
                        item,
                        active=active,
                        bars=bars[listing],
                        mapping_revision=self._mapping_column_digest(
                            listing,
                            item.provider,
                            item.as_of,
                            mappings.pop(listing, ()),
                        ),
                        raw_digest=raw_digests[listing],
                        action_evidence=self._action_evidence_digest(
                            listing,
                            item.provider,
                            _evidence_wire(action_rows, _ACTION_EVIDENCE_COLUMNS),
                            _evidence_wire(revisions.pop(listing, ()), _ACTION_REVISION_COLUMNS),
                        ),
                    )
                    refreshes.append(
                        _AdjustedRefresh(
                            listing_id=listing,
                            provider=item.provider,
                            points=item.adjusted_closes,
                            scope_start=item.history_start,
                            scope_end=item.history_end,
                            full_history=item.history_start == earliest[listing],
                            earliest_session=earliest[listing],
                            receipt=receipt_for,
                            tolerance=item.adjusted_tolerance,
                            actions={action.effective_date for action in item.actions},
                            implied=_implied_factors(
                                item.actions, bars[listing], item.settled_actions
                            ),
                            append_scale=item.append_scale if not any(count.values()) else None,
                            settled=item.settled_session,
                        )
                    )
                receipts = [
                    (receipt, {**count, **revision.disclosed})
                    for (revision, receipt), count in zip(
                        self._reconcile_provider_adjusted_series(
                            connection, refreshes, observed_at=observed_at
                        ),
                        counts,
                        strict=True,
                    )
                ]
                self._insert_receipts(connection, [receipt for receipt, _ in receipts])
            return tuple(receipts)
        finally:
            if _connection is None:
                connection.close()

    def _audit_reads(
        self, connection: duckdb.DuckDBPyConnection, observations: Sequence[ActionAuditObservation]
    ) -> tuple[dict[str, Any], ...]:
        """The observations' listings' evidence by listing, each table read once for all."""
        ids = sorted(item.listing_id for item in observations)
        providers = {item.listing_id: item.provider for item in observations}

        def rows(sql: str) -> dict[str, list[pa.RecordBatch]]:
            return _market_evidence_batches(connection, sql, [ids, [providers[key] for key in ids]])

        scope = """EXISTS (
            SELECT 1 FROM (
                SELECT unnest(?::VARCHAR[]) AS wanted_listing,
                       unnest(?::VARCHAR[]) AS wanted_provider
            ) AS wanted
            WHERE wanted_listing = listing_id AND wanted_provider = provider
        )"""
        actions = rows(
            f"""
            SELECT listing_id, effective_date, action_kind, payload_hash, status,
                   new_shares_per_old_share, cash_amount, provisional, provenance
            FROM corporate_action_current WHERE {scope}
            ORDER BY listing_id, effective_date, action_kind
            """
        )
        revisions = rows(
            f"""
            SELECT listing_id, effective_date, action_kind, revision_kind,
                   prior_payload_hash, next_payload_hash
            FROM corporate_action_revision WHERE {scope}
            ORDER BY listing_id, effective_date, action_kind, revision_id
            """
        )
        # Each observation's own bars as columns: its provider's sessions in its window.
        ordered = sorted(observations, key=lambda item: item.listing_id)
        window = connection.sql(
            "SELECT o.item, b.session_date, b.close FROM raw_daily_bar_current AS b JOIN"
            " (SELECT unnest($ids::VARCHAR[]) AS listing_id,"
            " unnest($providers::VARCHAR[]) AS provider, unnest($starts::DATE[]) AS first,"
            " unnest($ends::DATE[]) AS last, generate_subscripts($ids::VARCHAR[], 1) - 1 AS item)"
            " AS o ON b.listing_id = o.listing_id AND b.provider = o.provider"
            " AND b.session_date BETWEEN o.first AND o.last ORDER BY o.item, b.session_date",
            params={
                "ids": [item.listing_id for item in ordered],
                "providers": [item.provider for item in ordered],
                "starts": [item.history_start for item in ordered],
                "ends": [item.history_end for item in ordered],
            },
        ).to_arrow_table()
        bounds = np.searchsorted(
            window.column("item").to_numpy(), np.arange(len(ordered) + 1), side="left"
        )
        days = window.column("session_date").to_numpy().astype("datetime64[D]")
        closes = window.column("close").to_numpy()
        bars = {
            item.listing_id: _BarColumns(
                days[bounds[index] : bounds[index + 1]], closes[bounds[index] : bounds[index + 1]]
            )
            for index, item in enumerate(ordered)
        }
        found = connection.execute(
            f"""
            SELECT listing_id, min(session_date) AS earliest FROM raw_daily_bar_current
            WHERE {scope} GROUP BY listing_id
            """,
            [ids, [providers[key] for key in ids]],
        ).fetchnumpy()
        earliest_by_listing = dict(
            zip(
                found["listing_id"],
                found["earliest"].astype("datetime64[D]").astype(object),
                strict=True,
            )
        )
        earliest = {listing: earliest_by_listing.get(listing) for listing in ids}
        mappings = rows(
            f"""
            SELECT listing_id, provider_symbol, effective_from, effective_to,
                   lifecycle_state
            FROM provider_symbol_mapping WHERE {scope} ORDER BY listing_id, effective_from
            """
        )
        raw_digests = self._raw_evidence_hashes(
            connection,
            {
                item.listing_id: (item.provider, item.history_start, item.history_end)
                for item in observations
            },
            audit="record",
        )
        return actions, revisions, bars, earliest, mappings, raw_digests

    @staticmethod
    def _insert_receipts(
        connection: duckdb.DuckDBPyConnection, receipts: Sequence[ActionAuditReceipt]
    ) -> None:
        """Insert the receipts as one staged relation; a receipt already held is kept."""
        connection.register(
            "action_audit_receipt_stage",
            pa.Table.from_pylist([receipt.__dict__ for receipt in receipts]),
        )
        try:
            connection.execute(
                f"""
                INSERT INTO action_audit_receipt ({", ".join(_RECEIPT_COLUMNS)})
                SELECT {", ".join(_RECEIPT_COLUMNS)} FROM action_audit_receipt_stage
                ON CONFLICT (receipt_hash) DO NOTHING
                """
            )
        finally:
            connection.unregister("action_audit_receipt_stage")

    def _audit_receipt(
        self,
        manifest: UniverseManifest,
        item: ActionAuditObservation,
        *,
        bars: _BarColumns,
        active: tuple[CorporateActionEvent, ...],
        adjusted: AdjustedHistory,
        **evidence: Any,
    ) -> ActionAuditReceipt:
        """One observation's receipt, once its bars (as columns) cover its stored closes
        exactly."""
        if not len(bars.sessions) or not np.array_equal(bars.sessions, adjusted.sessions):
            raise ActionAuditScopeInsufficient(
                "adjusted-close audit does not exactly cover canonical sessions"
            )
        payload = receipt_payload(
            manifest,
            item,
            sessions=bars.sessions,
            closes=bars.closes,
            adjusted=adjusted,
            active=active,
            action_set_digest=self._action_set_digest(item.listing_id, active),
            adjusted_digest=self._adjusted_evidence_column_digest(
                item.listing_id,
                item.provider,
                item.history_start,
                item.history_end,
                pa.array(adjusted.sessions, pa.date32()),
                pa.array(adjusted.closes, pa.float64()),
            ),
            **evidence,
        )
        return ActionAuditReceipt(_canonical_hash(payload), **payload)

    def reusable_action_audit_receipt(
        self,
        manifest: UniverseManifest,
        *,
        listing_id: str,
        provider: str,
        requested_as_of: date,
        now: datetime,
        allow_equivalent_manifest: bool = False,
        _connection: duckdb.DuckDBPyConnection | None = None,
        cutoff_us: int | None = None,
    ) -> ActionAuditReceipt | None:
        """Return a still-valid full-history receipt; TTL is a budget, never proof of truth.

        This answers the acquisition-budget question -- may a recent audit
        suppress a new full-history provider audit? -- so only a receipt that
        covers the listing's whole current history as of ``requested_as_of``
        can answer it, and it must still prove the current bytes over that whole
        range (``_action_audit_receipt_verifies``).
        """
        now = _utc_naive(now)
        self._assert_manifest_scope(manifest, [listing_id])
        connection = _connection or self._connect(read_only=True)
        owns_connection = _connection is None
        try:
            with self.market_reads(
                cutoff_us=world_reads.cutoff(now) if cutoff_us is None else cutoff_us,
                listings=(listing_id,),
            ) as (reader, tables):
                earliest = storage.first(
                    reader.execute(
                        f"""
                    SELECT min(session_date) FROM {tables["bars"]}
                    WHERE listing_id = ? AND provider = ? AND session_date <= ?
                    """,
                        [listing_id, provider, requested_as_of],
                    )
                )[0]
                if earliest is None:
                    return None
                candidates = self._action_audit_candidates(
                    connection,
                    listings=(listing_id,),
                    provider=provider,
                    requested_as_of=requested_as_of,
                    manifest_revision=None
                    if allow_equivalent_manifest
                    else manifest.revision_sha256,
                )
                if not candidates:
                    return None
                evidence = self._action_audit_evidence(
                    reader,
                    listing_id=listing_id,
                    provider=provider,
                    requested_as_of=requested_as_of,
                    history_start=earliest,
                    history_end=requested_as_of,
                    tables=tables,
                )
                # Equal observation times do not order revisions. A hash tie-break
                # may put superseded evidence first, so test candidates against the
                # current bytes rather than treating that arbitrary first row as
                # the only possible proof. Every original reuse check still holds.
                for receipt in candidates:
                    if receipt.history_start > earliest or receipt.history_end < requested_as_of:
                        continue
                    if self._action_audit_receipt_verifies(receipt, evidence, now=now):
                        return receipt
                return None
        finally:
            if owns_connection:
                connection.close()

    def verified_action_audit_receipt(
        self,
        manifest: UniverseManifest,
        *,
        receipt_hash: str,
        listing_id: str,
        provider: str,
        requested_as_of: date,
        now: datetime,
        allow_historical: bool = False,
        allow_equivalent_manifest: bool = False,
        cutoff_us: int | None = None,
    ) -> ActionAuditReceipt | None:
        """Verify an exact consumed receipt over its recorded range, not a new audit budget.

        Historical verification retains the recorded observation and scope, ignoring
        only acquisition freshness and an equivalent membership manifest revision.
        Equivalent manifests can also be admitted without relaxing freshness.
        """
        self._assert_manifest_scope(manifest, [listing_id])
        with self._connect(read_only=True) as connection:
            receipt = self._rebindable_action_audit_receipt(
                connection,
                listing_id=listing_id,
                provider=provider,
                requested_as_of=requested_as_of,
                now=now,
                manifest_revision=(
                    None
                    if allow_historical or allow_equivalent_manifest
                    else manifest.revision_sha256
                ),
                receipt_hash=receipt_hash,
                allow_historical=allow_historical,
                cutoff_us=cutoff_us,
            )
        if receipt is None or receipt.observed_at > _utc_naive(now):
            return None
        payload = {key: value for key, value in receipt.__dict__.items() if key != "receipt_hash"}
        return receipt if _canonical_hash(payload) == receipt_hash else None

    # -- evidence reuse validation: one owner for every reuse question ------

    def _action_audit_candidates(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        listings: Sequence[str],
        provider: str,
        requested_as_of: date,
        manifest_revision: str | None,
    ) -> tuple[ActionAuditReceipt, ...]:
        """Receipts by listing for one session, newest first; one manifest's or any."""
        manifest_clause = "" if manifest_revision is None else "AND receipt.manifest_revision = ?"
        parameters: list[object] = [list(listings), provider, requested_as_of]
        if manifest_revision is not None:
            parameters.append(manifest_revision)
        with (
            closing(
                connection.sql(
                    f"""
            SELECT receipt.receipt_hash, receipt.listing_id, receipt.provider,
                   receipt.manifest_revision, receipt.mapping_revision,
                   receipt.requested_as_of, receipt.history_start, receipt.history_end,
                   receipt.raw_evidence_hash, receipt.action_set_hash,
                   receipt.action_evidence_hash,
                   receipt.provider_adjusted_close_evidence_hash,
                   receipt.max_adjusted_close_difference_bps,
                   receipt.adjusted_close_mismatch_count,
                   receipt.first_adjusted_close_mismatch_session,
                   receipt.diagnostic_policy_hash, receipt.observed_at
            FROM action_audit_receipt AS receipt
            WHERE receipt.listing_id IN (SELECT unnest(?::VARCHAR[])) AND receipt.provider = ?
              AND receipt.requested_as_of = ?
              {manifest_clause}
            ORDER BY receipt.listing_id, receipt.observed_at DESC, receipt.receipt_hash DESC
            """,
                    params=parameters,
                )
            ) as relation,
            relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
        ):
            return tuple(_read_market_records(reader, lambda row: ActionAuditReceipt(*row)))

    def _action_audit_evidence(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        listing_id: str,
        provider: str,
        requested_as_of: date,
        history_start: date,
        history_end: date,
        tables: Mapping[str, str] = world_reads.WORKSPACE,
        preloaded: Mapping[str, dict[str, object]] | None = None,
    ) -> dict[str, object]:
        """The listing's evidence from this snapshot over its receipt's exact range."""
        if preloaded is None:
            preloaded = self._action_audit_evidence_batch(
                connection,
                (listing_id,),
                provider,
                requested_as_of,
                history_start,
                history_end,
                tables,
            )
        return preloaded[listing_id]

    def _action_audit_evidence_batch(
        self,
        connection: duckdb.DuckDBPyConnection,
        listings: Sequence[str],
        provider: str,
        requested_as_of: date,
        history_start: date,
        history_end: date,
        tables: Mapping[str, str],
    ) -> dict[str, dict[str, object]]:
        """Read each evidence relation once for receipts with the same provider and range."""

        def rows(relation: str, columns: str, order: str) -> dict[str, list[pa.RecordBatch]]:
            return _market_evidence_batches(
                connection,
                f"""
                SELECT listing_id, {columns} FROM {tables[relation]}
                WHERE listing_id IN (SELECT unnest(?::VARCHAR[])) AND provider = ?
                ORDER BY listing_id, {order}
                """,
                [list(listings), provider],
            )

        mappings = rows(
            "mappings",
            "provider_symbol, effective_from, effective_to, lifecycle_state",
            "effective_from",
        )
        sessions: dict[str, set[date]] = {}
        raw = self._raw_evidence_hashes(
            connection,
            {listing: (provider, history_start, history_end) for listing in listings},
            tables,
            sessions=sessions,
            audit="read",
        )
        active = rows(
            "actions",
            "status, effective_date, action_kind, new_shares_per_old_share, cash_amount, "
            "provisional, provenance",
            "effective_date, action_kind",
        )
        current = rows(
            "action_evidence",
            "effective_date, action_kind, payload_hash, status",
            "effective_date, action_kind",
        )
        revisions = rows(
            "action_revisions",
            "effective_date, action_kind, revision_kind, prior_payload_hash, next_payload_hash",
            "effective_date, action_kind, revision_id",
        )
        adjusted = self._adjusted_audit_evidence(
            connection, tables["adjusted"], provider, history_start, history_end, sessions
        )
        result = {}
        for listing in listings:
            actions = _active_actions(active.pop(listing, ()), listing, provider)
            result[listing] = {
                "mapping_revision": self._mapping_column_digest(
                    listing, provider, requested_as_of, mappings.pop(listing, ())
                ),
                "raw_evidence_hash": raw[listing],
                "action_set_hash": self._action_set_digest(listing, actions),
                "action_evidence_hash": self._action_evidence_digest(
                    listing,
                    provider,
                    _evidence_wire(current.pop(listing, ()), _ACTION_EVIDENCE_COLUMNS),
                    _evidence_wire(revisions.pop(listing, ()), _ACTION_REVISION_COLUMNS),
                ),
                "provider_adjusted_close_evidence_hash": adjusted[listing],
            }
        return result

    def _adjusted_audit_evidence(
        self,
        connection: duckdb.DuckDBPyConnection,
        table: str,
        provider: str,
        history_start: date,
        history_end: date,
        sessions: Mapping[str, set[date]],
    ) -> dict[str, str | None]:
        result = {
            listing: None if days else blake3_digest(b"[]") for listing, days in sessions.items()
        }
        relation = connection.sql(
            f"""
            SELECT listing_id, session_date, adjusted_close FROM {table}
            WHERE listing_id IN (SELECT unnest(?::VARCHAR[])) AND provider = ?
              AND session_date BETWEEN ? AND ?
            ORDER BY listing_id, session_date
            """,
            params=[list(sessions), provider, history_start, history_end],
        )
        with closing(relation), relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader:
            for listing, held in self._listing_tables(reader):
                days = held["session_date"].combine_chunks()
                expected = np.fromiter(sorted(sessions[listing]), dtype="datetime64[D]")
                if not np.array_equal(np.unique(days.to_numpy(zero_copy_only=False)), expected):
                    result[listing] = None
                    continue
                result[listing] = self._adjusted_evidence_column_digest(
                    listing,
                    provider,
                    history_start,
                    history_end,
                    days,
                    held["adjusted_close"].combine_chunks(),
                )
        return result

    @staticmethod
    def _action_audit_receipt_current(
        receipt: ActionAuditReceipt, *, now: datetime, allow_historical: bool = False
    ) -> bool:
        """Check freshness, complete diagnostics, and the installed policy.

        A receipt these refuse is refused by the complete validator whatever
        the current bytes say, so a caller may skip the byte evidence for it. The
        rules live here once; ``_action_audit_receipt_verifies`` applies them
        before the byte comparison.
        Historical reads admit older observations, never future ones.
        """
        return not (
            (not allow_historical and _utc_naive(now) - receipt.observed_at >= timedelta(hours=24))
            or (allow_historical and receipt.observed_at > _utc_naive(now))
            or receipt.provider_adjusted_close_evidence_hash is None
            or receipt.max_adjusted_close_difference_bps is None
            or receipt.adjusted_close_mismatch_count is None
            or receipt.diagnostic_policy_hash != ADJUSTED_CLOSE_DIAGNOSTIC_POLICY_HASH
        )

    @staticmethod
    def _action_audit_receipt_verifies(
        receipt: ActionAuditReceipt,
        evidence: Mapping[str, object],
        *,
        now: datetime,
        allow_historical: bool = False,
    ) -> bool:
        """Every reuse check: fresh, same mapping, same bytes, complete diagnostics.

        ``evidence`` is the current ``_action_audit_evidence`` over the range the
        caller holds the receipt to -- the whole history for the acquisition
        budget, the receipt's own recorded range for rebinding.
        Historical verification changes only the acquisition freshness check.
        """
        return MarketDataRepository._action_audit_receipt_current(
            receipt, now=now, allow_historical=allow_historical
        ) and not (
            receipt.mapping_revision != evidence["mapping_revision"]
            or receipt.raw_evidence_hash != evidence["raw_evidence_hash"]
            or receipt.action_set_hash != evidence["action_set_hash"]
            or receipt.action_evidence_hash != evidence["action_evidence_hash"]
            or evidence["provider_adjusted_close_evidence_hash"] is None
            or receipt.provider_adjusted_close_evidence_hash
            != evidence["provider_adjusted_close_evidence_hash"]
        )

    def _rebindable_action_audit_receipt(
        self,
        connection: duckdb.DuckDBPyConnection,
        *,
        listing_id: str,
        provider: str,
        requested_as_of: date,
        now: datetime,
        manifest_revision: str | None,
        receipt_hash: str | None = None,
        candidate_hashes: frozenset[str] | None = None,
        allow_historical: bool = False,
        verified: frozenset[str] = frozenset(),
        cutoff_us: int | None = None,
    ) -> ActionAuditReceipt | None:
        """The first receipt `_rebindable_action_audit_receipts` finds still proving its range.

        Membership revision is not market-data content, so a derived manifest inherits exactly the
        scope its ancestor audited, re-verified against current bytes; nothing is re-observed.
        """
        return next(
            self._rebindable_action_audit_receipts(
                self._action_audit_candidates(
                    connection,
                    listings=(listing_id,),
                    provider=provider,
                    requested_as_of=requested_as_of,
                    manifest_revision=manifest_revision,
                ),
                provider=provider,
                requested_as_of=requested_as_of,
                now=now,
                receipt_hash=receipt_hash,
                candidate_hashes=candidate_hashes,
                allow_historical=allow_historical,
                verified=verified,
                cutoff_us=cutoff_us,
            ),
            None,
        )

    def _rebindable_action_audit_receipts(
        self,
        candidates: Iterable[ActionAuditReceipt],
        *,
        provider: str,
        requested_as_of: date,
        now: datetime,
        receipt_hash: str | None = None,
        candidate_hashes: frozenset[str] | None = None,
        allow_historical: bool = False,
        verified: frozenset[str] = frozenset(),
        cutoff_us: int | None = None,
        first_per_listing: bool = True,
    ) -> Iterator[ActionAuditReceipt]:
        """Validate receipts in each listing's candidate order, sharing equal-range reads.

        Each round consumes a candidate per remaining listing. The reader snapshot retains
        its evidence per listing and recorded range. The opportunistic binder asks for all
        valid candidates so a later audit never displaces a still-valid older scope.
        """
        eligible: dict[str, list[ActionAuditReceipt]] = {}
        for receipt in candidates:
            if receipt_hash is not None and receipt.receipt_hash != receipt_hash:
                continue
            if candidate_hashes is not None and receipt.receipt_hash not in candidate_hashes:
                continue
            if receipt.history_end < requested_as_of or not self._action_audit_receipt_current(
                receipt, now=now, allow_historical=allow_historical
            ):
                continue
            eligible.setdefault(receipt.listing_id, []).append(receipt)
        if not eligible:
            return
        pending = {listing: iter(receipts) for listing, receipts in eligible.items()}
        readouts: dict[tuple[date, date], dict[str, dict[str, object]]] = {}
        with self.market_reads(
            cutoff_us=world_reads.cutoff(now) if cutoff_us is None else cutoff_us,
            listings=tuple(pending),
        ) as (reader, tables):
            while pending:
                accepted: list[ActionAuditReceipt] = []
                scopes: dict[tuple[date, date], dict[str, ActionAuditReceipt]] = {}
                for listing, receipts in tuple(pending.items()):
                    receipt = next(receipts, None)
                    if receipt is None:
                        pending.pop(listing)
                    elif receipt.receipt_hash in verified:
                        accepted.append(receipt)
                    else:
                        audited = (receipt.history_start, receipt.history_end)
                        scopes.setdefault(audited, {})[listing] = receipt

                for (start, end), group in scopes.items():
                    evidence = readouts.setdefault((start, end), {})
                    unread = tuple(listing for listing in group if listing not in evidence)
                    if unread:
                        evidence.update(
                            self._action_audit_evidence_batch(
                                reader, unread, provider, requested_as_of, start, end, tables
                            )
                        )
                    for listing, receipt in group.items():
                        value = self._action_audit_evidence(
                            reader,
                            listing_id=listing,
                            provider=provider,
                            requested_as_of=requested_as_of,
                            history_start=start,
                            history_end=end,
                            tables=tables,
                            preloaded=evidence,
                        )
                        if self._action_audit_receipt_verifies(
                            receipt, value, now=now, allow_historical=allow_historical
                        ):
                            accepted.append(receipt)

                for receipt in accepted:
                    if first_per_listing:
                        pending.pop(receipt.listing_id)
                    yield receipt

    @staticmethod
    def _rebound_receipt(receipt: ActionAuditReceipt, manifest_revision: str) -> ActionAuditReceipt:
        payload = {key: value for key, value in receipt.__dict__.items() if key != "receipt_hash"}
        payload["manifest_revision"] = manifest_revision
        return ActionAuditReceipt(_canonical_hash(payload), **payload)

    def bind_available_action_audit_receipts_to_manifest(
        self,
        target_manifest: UniverseManifest,
        *,
        requested_as_of: date,
        now: datetime,
        cutoff_us: int | None = None,
    ) -> tuple[str, ...]:
        """Bind currently equivalent listing evidence to a derived manifest.

        Membership revision is not market-data content.  A recently validated
        receipt from an ancestor manifest may therefore be rebound only after
        rechecking the current mapping, raw rows, actions, adjusted series,
        diagnostic policy, coverage, and TTL -- over the range that receipt
        audited (``_rebindable_action_audit_receipt``).  Missing or drifted
        listings are omitted so the caller can fetch only that remainder.
        Answers the listings bound by this call; a listing whose copies
        already cover every other manifest's evidence for the session is
        not re-judged, so repeated calls cost the candidate query alone.
        """
        if not target_manifest.listings:
            return ()
        now = _utc_naive(now)
        prepared: list[ActionAuditReceipt] = []
        connection = self._connect()
        try:
            # Only another manifest's receipt can produce a new binding, and a
            # binding copies that receipt as recorded, so a listing is a
            # candidate exactly when another manifest holds same-session
            # evidence this manifest holds no copy of: content, not presence.
            # Nothing about instants prunes here. A receipt sealed earlier may
            # prove today's bytes while a later one does not -- over another
            # range, and over the same range too: a full audit that sealed a
            # tail that has since been restored by a rolling audit leaves the
            # older full receipt valid and the later one refused, and the
            # restoring receipt covers only the window. Whether a receipt
            # still proves its range is the validator's answer alone. A
            # listing whose copies cover everything the other manifests hold
            # is skipped without re-validation (the coordinator calls this
            # once per cycle); a copy bound earlier that no longer proves the
            # bytes does not hide evidence the parent audited since; an
            # unheld receipt the validator refuses is judged again next call
            # until its freshness ends, one digest per range. This query
            # admits no evidence: every candidate below still goes through
            # the complete reuse validator, whose byte-free refusals
            # (freshness, completeness, policy) are the only pruning before
            # the bytes are read, so nothing that could verify today is left
            # unjudged.
            with _market_records(
                connection,
                f"""
                    SELECT {", ".join(f"other.{name}" for name in _RECEIPT_COLUMNS)}
                    FROM action_audit_receipt AS other
                    WHERE other.provider = ? AND other.requested_as_of = ?
                      AND other.manifest_revision != ?
                      AND other.listing_id IN (SELECT unnest(?::VARCHAR[]))
                      AND NOT EXISTS (
                          SELECT 1 FROM action_audit_receipt AS bound
                          WHERE bound.listing_id = other.listing_id
                            AND bound.provider = other.provider
                            AND bound.requested_as_of = other.requested_as_of
                            AND bound.manifest_revision = ?
                            AND bound.mapping_revision IS NOT DISTINCT FROM other.mapping_revision
                            AND bound.history_start = other.history_start
                            AND bound.history_end = other.history_end
                            AND bound.raw_evidence_hash = other.raw_evidence_hash
                            AND bound.action_set_hash = other.action_set_hash
                            AND bound.action_evidence_hash = other.action_evidence_hash
                            AND bound.provider_adjusted_close_evidence_hash
                                IS NOT DISTINCT FROM other.provider_adjusted_close_evidence_hash
                            AND bound.max_adjusted_close_difference_bps
                                IS NOT DISTINCT FROM other.max_adjusted_close_difference_bps
                            AND bound.adjusted_close_mismatch_count
                                IS NOT DISTINCT FROM other.adjusted_close_mismatch_count
                            AND bound.first_adjusted_close_mismatch_session
                                IS NOT DISTINCT FROM other.first_adjusted_close_mismatch_session
                            AND bound.diagnostic_policy_hash
                                IS NOT DISTINCT FROM other.diagnostic_policy_hash
                            AND bound.observed_at = other.observed_at
                      )
                    ORDER BY other.listing_id, other.observed_at DESC, other.receipt_hash DESC
                    """,
                [
                    target_manifest.profile.provider,
                    requested_as_of,
                    target_manifest.revision_sha256,
                    [listing.listing_id for listing in target_manifest.listings],
                    target_manifest.revision_sha256,
                ],
                lambda row: ActionAuditReceipt(*row),
            ) as records:
                candidates = tuple(records)
            reusable = self._rebindable_action_audit_receipts(
                candidates,
                provider=target_manifest.profile.provider,
                requested_as_of=requested_as_of,
                now=now,
                cutoff_us=cutoff_us,
                first_per_listing=False,
            )
            prepared = [
                self._rebound_receipt(receipt, target_manifest.revision_sha256)
                for receipt in reusable
            ]
            if prepared:
                self._insert_rebound_receipts(connection, prepared)
        finally:
            connection.close()
        return tuple(sorted({receipt.listing_id for receipt in prepared}))

    @staticmethod
    def _insert_rebound_receipts(
        connection: duckdb.DuckDBPyConnection, prepared: Sequence[ActionAuditReceipt]
    ) -> None:
        """One transaction for every rebound receipt; a refusal leaves none behind.

        Offered as one relation (`_staged_rows`) rather than a statement per receipt, a
        derived manifest's hundreds of receipts each paid the key probe of the conflict
        clause. Of receipts with one hash the first is offered, as the statement per
        receipt kept the first and skipped the rest.
        """
        first: dict[str, ActionAuditReceipt] = {}
        for receipt in prepared:
            first.setdefault(receipt.receipt_hash, receipt)
        receipts = tuple(first.values())
        with (
            storage.transaction(connection),
            _staged_rows(
                connection,
                "rebound_action_audit_receipt_stage",
                {
                    "receipt_hash": pa.array([r.receipt_hash for r in receipts], pa.string()),
                    "listing_id": pa.array([r.listing_id for r in receipts], pa.string()),
                    "provider": pa.array([r.provider for r in receipts], pa.string()),
                    "manifest_revision": pa.array(
                        [r.manifest_revision for r in receipts], pa.string()
                    ),
                    "mapping_revision": pa.array(
                        [r.mapping_revision for r in receipts], pa.string()
                    ),
                    "requested_as_of": pa.array([r.requested_as_of for r in receipts], pa.date32()),
                    "history_start": pa.array([r.history_start for r in receipts], pa.date32()),
                    "history_end": pa.array([r.history_end for r in receipts], pa.date32()),
                    "raw_evidence_hash": pa.array(
                        [r.raw_evidence_hash for r in receipts], pa.string()
                    ),
                    "action_set_hash": pa.array([r.action_set_hash for r in receipts], pa.string()),
                    "action_evidence_hash": pa.array(
                        [r.action_evidence_hash for r in receipts], pa.string()
                    ),
                    "provider_adjusted_close_evidence_hash": pa.array(
                        [r.provider_adjusted_close_evidence_hash for r in receipts], pa.string()
                    ),
                    "max_adjusted_close_difference_bps": pa.array(
                        [r.max_adjusted_close_difference_bps for r in receipts], pa.float64()
                    ),
                    "adjusted_close_mismatch_count": pa.array(
                        [r.adjusted_close_mismatch_count for r in receipts], pa.int32()
                    ),
                    "first_adjusted_close_mismatch_session": pa.array(
                        [r.first_adjusted_close_mismatch_session for r in receipts], pa.date32()
                    ),
                    "diagnostic_policy_hash": pa.array(
                        [r.diagnostic_policy_hash for r in receipts], pa.string()
                    ),
                    "observed_at": pa.array([r.observed_at for r in receipts], pa.timestamp("us")),
                },
            ) as stage,
        ):
            connection.execute(
                f"""
                    INSERT INTO action_audit_receipt (
                        receipt_hash, listing_id, provider, manifest_revision, mapping_revision,
                        requested_as_of, history_start, history_end, raw_evidence_hash,
                        action_set_hash, action_evidence_hash,
                        provider_adjusted_close_evidence_hash,
                        max_adjusted_close_difference_bps, adjusted_close_mismatch_count,
                        first_adjusted_close_mismatch_session, diagnostic_policy_hash,
                        observed_at
                    )
                    SELECT receipt_hash, listing_id, provider, manifest_revision,
                        mapping_revision, requested_as_of, history_start, history_end,
                        raw_evidence_hash, action_set_hash, action_evidence_hash,
                        provider_adjusted_close_evidence_hash,
                        max_adjusted_close_difference_bps, adjusted_close_mismatch_count,
                        first_adjusted_close_mismatch_session, diagnostic_policy_hash,
                        observed_at
                    FROM {stage}
                    ON CONFLICT (receipt_hash) DO NOTHING
                    """
            )

    def latest_action_audit_receipt(
        self, *, listing_id: str, provider: str
    ) -> ActionAuditReceipt | None:
        """Return the newest full provider audit for coordinator chain seeding."""
        return self.latest_action_audit_receipts((listing_id,), provider=provider).get(listing_id)

    def latest_action_audit_receipts(
        self,
        listing_ids: tuple[str, ...],
        *,
        provider: str,
        requested_as_of: date | None = None,
    ) -> dict[str, ActionAuditReceipt]:
        """Return the newest provider audits in one authoritative scan.

        Without ``requested_as_of``: the newest full-history audit per listing
        (the coordinator's chain seed). With it: the newest audit sealed for
        that session in whatever scope it was run -- the rolling window of a
        daily maintenance or a full history -- so governance that runs after
        the maintenance reads the same receipt the maintenance itself
        reported, not a differently scoped older one.
        """
        ordered_ids = tuple(sorted(set(listing_ids)))
        if not ordered_ids:
            return {}
        placeholders = ",".join("?" for _ in ordered_ids)
        if requested_as_of is None:
            scope_clause = "AND receipt.history_start <= earliest.earliest_session"
            scope_parameters: list[object] = []
        else:
            scope_clause = "AND receipt.requested_as_of = ?"
            scope_parameters = [requested_as_of]
        connection = self._connect(read_only=True)
        try:
            with _market_records(
                connection,
                f"""
                WITH earliest AS (
                    SELECT listing_id, min(session_date) AS earliest_session
                    FROM raw_daily_bar_current
                    WHERE provider = ? AND listing_id IN ({placeholders})
                    GROUP BY listing_id
                )
                SELECT receipt_hash, listing_id, provider, manifest_revision, mapping_revision,
                       requested_as_of, history_start, history_end, raw_evidence_hash,
                       action_set_hash, action_evidence_hash,
                       provider_adjusted_close_evidence_hash,
                       max_adjusted_close_difference_bps, adjusted_close_mismatch_count,
                       first_adjusted_close_mismatch_session, diagnostic_policy_hash, observed_at
                FROM action_audit_receipt AS receipt
                JOIN earliest USING (listing_id)
                WHERE receipt.provider = ?
                  AND receipt.listing_id IN ({placeholders})
                  {scope_clause}
                QUALIFY row_number() OVER (
                    PARTITION BY receipt.listing_id
                    ORDER BY receipt.observed_at DESC, receipt.requested_as_of DESC,
                             receipt.receipt_hash DESC
                ) = 1
                """,
                [provider, *ordered_ids, provider, *ordered_ids, *scope_parameters],
                lambda row: ActionAuditReceipt(*row),
            ) as records:
                return {receipt.listing_id: receipt for receipt in records}
        finally:
            connection.close()

    def full_action_audit_receipt_hashes(self, receipt_hashes: tuple[str, ...]) -> frozenset[str]:
        """Validate that provider receipts cover the complete current raw range."""
        ordered_hashes = tuple(sorted(set(receipt_hashes)))
        if not ordered_hashes:
            return frozenset()
        placeholders = ",".join("?" for _ in ordered_hashes)
        connection = self._connect(read_only=True)
        try:
            rows = connection.execute(
                f"""
                WITH earliest AS (
                    SELECT listing_id, provider, min(session_date) AS earliest_session
                    FROM raw_daily_bar_current
                    GROUP BY listing_id, provider
                )
                SELECT receipt.receipt_hash
                FROM action_audit_receipt AS receipt
                JOIN earliest USING (listing_id, provider)
                WHERE receipt.receipt_hash IN ({placeholders})
                  AND receipt.history_start <= earliest.earliest_session
                """,
                list(ordered_hashes),
            ).fetchnumpy()["receipt_hash"]
        finally:
            connection.close()
        return frozenset(rows.tolist())

    def bind_action_audit_receipts_to_manifest(
        self,
        source_manifest: UniverseManifest,
        target_manifest: UniverseManifest,
        *,
        requested_as_of: date,
        now: datetime,
        verified: frozenset[str] = frozenset(),
        cutoff_us: int | None = None,
    ) -> tuple[str, ...]:
        """Bind unchanged audit evidence to a derived manifest revision; answer the bound receipts.

        The parent's receipt for this session, in the scope it audited (a rolling window or a full
        history), is copied exactly to the child once that scope still verifies against current
        bytes, or is in ``verified`` (copies this cycle bound from bytes it had just verified). No
        TTL is refreshed and nothing re-observed. A listing whose parent receipt is missing,
        expired or no longer matches refuses the whole binding.
        """
        source_ids = {item.listing_id for item in source_manifest.listings}
        target_ids = {item.listing_id for item in target_manifest.listings}
        if not target_ids.issubset(source_ids):
            raise ValueError("target manifest is not a subset of source audit scope")
        now = _utc_naive(now)
        connection = self._connect()
        try:
            provider = target_manifest.profile.provider
            selected = {
                receipt.listing_id: receipt
                for receipt in self._rebindable_action_audit_receipts(
                    self._action_audit_candidates(
                        connection,
                        listings=tuple(item.listing_id for item in target_manifest.listings),
                        provider=provider,
                        requested_as_of=requested_as_of,
                        manifest_revision=source_manifest.revision_sha256,
                    ),
                    provider=provider,
                    requested_as_of=requested_as_of,
                    now=now,
                    cutoff_us=cutoff_us,
                    verified=verified,
                )
            }
            prepared = []
            for listing in target_manifest.listings:
                receipt = selected.get(listing.listing_id)
                if receipt is None:
                    raise ValueError(
                        "source manifest has no reusable action-audit receipt: "
                        f"{listing.listing_id} as of {requested_as_of.isoformat()}"
                    )
                prepared.append(self._rebound_receipt(receipt, target_manifest.revision_sha256))
            self._insert_rebound_receipts(connection, prepared)
        finally:
            connection.close()
        return tuple(item.receipt_hash for item in prepared)

    def record_failures(
        self,
        failures: Iterable[FailureEvidence],
        *,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> None:
        """Persist listing and marketwide failure evidence in one transaction, as two set
        statements: each distinct attempt once (the first, as its conflict clause keeps), and
        each listing's review from its last failure, as one update per failure in turn leaves.

        ``_connection`` is the caller's open transaction, which the caller commits.
        """
        attempts, reviews = failure_writes(failures)
        if not attempts:
            return
        connection = _connection or self._connect()
        try:
            with storage.transaction(connection) if _connection is None else nullcontext():
                with _staged_rows(
                    connection,
                    "failed_provider_attempts",
                    {
                        "attempt_id": pa.array([row[0] for row in attempts], pa.string()),
                        "listing_id": pa.array([row[1] for row in attempts], pa.string()),
                        "failure_code": pa.array([row[2] for row in attempts], pa.string()),
                        "range_start": pa.array([row[3] for row in attempts], pa.date32()),
                        "range_end": pa.array([row[4] for row in attempts], pa.date32()),
                        "observed_at": pa.array([row[5] for row in attempts], pa.timestamp("us")),
                    },
                ) as staged:
                    connection.execute(
                        "INSERT INTO provider_attempt SELECT attempt_id, listing_id, failure_code,"
                        f" range_start, range_end, 'FAILURE', observed_at FROM {staged}"
                        " ON CONFLICT DO NOTHING"
                    )
                with _staged_rows(
                    connection,
                    "listings_under_review",
                    {
                        "listing_id": pa.array([row[0] for row in reviews], pa.string()),
                        "summary": pa.array([row[1] for row in reviews], pa.string()),
                        "updated_at": pa.array([row[2] for row in reviews], pa.timestamp("us")),
                    },
                ) as staged:
                    connection.execute(
                        "UPDATE data_quality SET quality_state = 'LISTING_REQUIRES_REVIEW',"
                        " summary = given.summary, updated_at = given.updated_at"
                        f" FROM {staged} AS given WHERE data_quality.listing_id = given.listing_id"
                    )
        finally:
            if _connection is None:
                connection.close()

    def health_report(
        self, manifest: UniverseManifest, *, run_id: str, case_token: str, as_of_session: date
    ) -> DataHealthReport:
        """Build a typed health report for the manifest's listing scope.

        Args:
            manifest: Frozen listings and profile to report.
            run_id: Identifier of the requesting maintenance run.
            case_token: Related maintenance case identifier.
            as_of_session: Session whose readiness is reported.

        Returns:
            Health findings for the manifest's listings.

        """
        connection = self._connect(read_only=True)
        try:
            with (
                closing(
                    connection.sql(
                        """
                    SELECT l.listing_id, l.display_symbol, q.latest_session, q.quality_state,
                        (SELECT CASE WHEN p.outcome = 'FAILURE' THEN p.failure_code ELSE NULL END
                         FROM provider_attempt p WHERE p.listing_id = l.listing_id
                         ORDER BY p.observed_at DESC LIMIT 1) AS provider_failure
                    FROM listing l JOIN data_quality q USING (listing_id)
                    WHERE l.market_profile_id = ? ORDER BY l.display_symbol
                    """,
                        params=[manifest.profile.market_profile_id],
                    )
                ) as relation,
                relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
            ):
                subjects = tuple(
                    _read_market_records(
                        reader,
                        lambda row: HealthSubject(
                            listing_id=str(row[0]),
                            symbol=str(row[1]),
                            latest_session=row[2],
                            expected_session=as_of_session,
                            quality_state=str(row[3]),
                            provider_failure=str(row[4]) if row[4] is not None else None,
                        ),
                    )
                )
        finally:
            connection.close()
        return DataHealthReport(
            run_id=run_id,
            case_token=case_token,
            market_profile_id=manifest.profile.market_profile_id,
            manifest_revision=manifest.revision_sha256,
            as_of_session=as_of_session,
            subjects=subjects,
        )

    @overload
    def raw_bar_tables(
        self,
        starts: Mapping[str, date | None],
        *,
        through: date | None = None,
        cutoff_us: int = world_reads.LATEST,
        _connection: duckdb.DuckDBPyConnection | None = None,
        as_iterator: Literal[False] = False,
    ) -> dict[str, pa.Table]: ...

    @overload
    def raw_bar_tables(
        self,
        starts: Mapping[str, date | None],
        *,
        through: date | None = None,
        cutoff_us: int = world_reads.LATEST,
        _connection: duckdb.DuckDBPyConnection | None = None,
        as_iterator: Literal[True],
    ) -> Generator[tuple[str, pa.Table], None, None]: ...

    def raw_bar_tables(
        self,
        starts: Mapping[str, date | None],
        *,
        through: date | None = None,
        cutoff_us: int = world_reads.LATEST,
        _connection: duckdb.DuckDBPyConnection | None = None,
        as_iterator: bool = False,
    ) -> dict[str, pa.Table] | Generator[tuple[str, pa.Table], None, None]:
        """Read the requested listings as Arrow, with inclusive per-listing starts and one end.

        A None bound leaves that end open. Each listing has a table in session order, empty
        when it has no bars in the requested window. The supplied connection keeps the
        caller's snapshot; a research copy remains bounded by its own selection.

        With ``as_iterator``, consume one listing at a time in query order and close the
        iterator before issuing another statement on the connection.
        """
        if as_iterator:
            return self._iter_raw_bar_tables(starts, through, cutoff_us, _connection)
        if not starts:
            return {}
        with self.market_reads(_connection, cutoff_us=cutoff_us, listings=tuple(starts)) as (
            connection,
            tables,
        ):
            return self._raw_bar_tables(connection, starts, through=through, tables=tables)

    @staticmethod
    def _raw_bar_relation(
        connection: duckdb.DuckDBPyConnection,
        starts: Mapping[str, date | None],
        *,
        through: date | None,
        tables: Mapping[str, str] = world_reads.WORKSPACE,
    ) -> duckdb.DuckDBPyRelation:
        listing_ids = list(starts)
        sql = f"SELECT {', '.join(_RAW_BAR_COLUMNS)} FROM {tables['bars']}"
        if len(listing_ids) == 1:
            sql += " WHERE listing_id = ?"
            params: list[object] = [listing_ids[0]]
        else:
            sql += " WHERE listing_id IN (SELECT unnest(?::VARCHAR[]))"
            params = [listing_ids]
        lower_bounds = set(starts.values())
        if None not in lower_bounds:
            sql += " AND session_date >= ?"
            params.append(min(bound for bound in lower_bounds if bound is not None))
        if through is not None:
            sql += " AND session_date <= ?"
            params.append(through)
        if len(lower_bounds) > 1:
            sql += (
                " AND session_date >= coalesce("
                "map_extract_value(map(?::VARCHAR[], ?::DATE[]), listing_id), DATE '-infinity')"
            )
            params.extend((listing_ids, list(starts.values())))
        order = "session_date" if len(listing_ids) == 1 else "listing_id, session_date"
        return connection.sql(f"{sql} ORDER BY {order}", params=params)

    @staticmethod
    def _listing_runs(listings: pa.Array) -> Iterator[tuple[str, int, int]]:
        encoded = pc.run_end_encode(listings)
        first = 0
        for listing, last in zip(
            encoded.values.to_numpy(zero_copy_only=False),
            encoded.run_ends.to_numpy(),
            strict=True,
        ):
            stop = int(last)
            yield listing, first, stop
            first = stop

    @classmethod
    def _listing_tables(cls, reader: pa.RecordBatchReader) -> Iterator[tuple[str, pa.Table]]:
        """Join each ordered listing's slices across bounded Arrow batches."""
        slices = (
            (listing, batch.slice(first, last - first))
            for batch in reader
            for listing, first, last in cls._listing_runs(batch.column("listing_id"))
        )
        for listing, group in groupby(slices, key=lambda item: item[0]):
            yield (
                listing,
                pa.Table.from_batches([batch for _, batch in group], schema=reader.schema),
            )

    @staticmethod
    def _raw_bar_tables(
        connection: duckdb.DuckDBPyConnection,
        starts: Mapping[str, date | None],
        *,
        through: date | None,
        tables: Mapping[str, str] = world_reads.WORKSPACE,
    ) -> dict[str, pa.Table]:
        """Execute the raw bar read on already resolved market relations."""
        if not starts:
            return {}
        relation = MarketDataRepository._raw_bar_relation(
            connection, starts, through=through, tables=tables
        )
        if len(starts) == 1:
            return {next(iter(starts)): relation.to_arrow_table(_RAW_BAR_READ_ROWS)}
        table = relation.to_arrow_table()
        bounds: dict[str, tuple[int, int]] = {}
        offset = 0
        # Each listing occupies one run, which can span adjacent Arrow chunks.
        for chunk in table.column("listing_id").chunks:
            for listing, first, last in MarketDataRepository._listing_runs(chunk):
                begin = offset + first
                bounds[listing] = (bounds.get(listing, (begin, begin))[0], offset + last)
            offset += len(chunk)
        result = dict.fromkeys(starts, table.slice(0, 0))
        result.update(
            (listing, table.slice(first, last - first)) for listing, (first, last) in bounds.items()
        )
        return result

    def _iter_raw_bar_tables(
        self,
        starts: Mapping[str, date | None],
        through: date | None,
        cutoff_us: int,
        connection: duckdb.DuckDBPyConnection | None,
    ) -> Generator[tuple[str, pa.Table], None, None]:
        """Fill one listing from bounded Arrow batches using the same selection query."""
        if not starts:
            return
        remaining = dict.fromkeys(starts)
        with self.market_reads(connection, cutoff_us=cutoff_us, listings=tuple(starts)) as (
            reading,
            tables,
        ):
            relation = self._raw_bar_relation(reading, starts, through=through, tables=tables)
            with closing(relation), relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader:
                for listing, held in self._listing_tables(reader):
                    remaining.pop(listing)
                    yield listing, held
                empty = reader.schema.empty_table()
        for listing in remaining:
            yield listing, empty

    def raw_bar_sessions_by_listing(
        self,
        listing_ids: Sequence[str],
        *,
        through: date | None = None,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, tuple[date, ...]]:
        """``raw_bar_sessions`` of many listings in one read: each one's session axis.

        Args:
            listing_ids: Durable listing identities; each answers, empty without bars.
            through: Last included session, if bounded.
            _connection: Existing read connection for a larger transaction.

        Returns:
            Each listing's ordered sessions.
        """
        if not listing_ids:
            return {}
        single = len(listing_ids) == 1
        axis = "list(session_date ORDER BY session_date)"
        with self.market_reads(_connection, listings=listing_ids) as (connection, tables):
            if single:
                sql = f"SELECT {axis} FROM {tables['bars']} WHERE listing_id = ?"
                params: list[object] = [listing_ids[0]]
            else:
                sql = (
                    f"SELECT listing_id, {axis} AS session_axis FROM {tables['bars']}"
                    " WHERE listing_id IN (SELECT unnest(?::VARCHAR[]))"
                )
                params = [list(listing_ids)]
            if through is not None:
                sql += " AND session_date <= ?"
                params.append(through)
            if single:
                (sessions,) = storage.first(connection.execute(sql, params))
                return {listing_ids[0]: tuple(sessions or ())}
            grouped = connection.execute(sql + " GROUP BY listing_id", params).fetchnumpy()
        sessions: dict[str, tuple[date, ...]] = dict.fromkeys(listing_ids, ())
        for listing, dates in zip(grouped["listing_id"], grouped["session_axis"], strict=True):
            sessions[listing] = tuple(dates.astype("datetime64[D]").tolist())
        return sessions

    def raw_bar_sessions(
        self,
        listing_id: str,
        *,
        through: date | None = None,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> tuple[date, ...]:
        """Return the ordered session axis of ``raw_bar_tables`` without its bars.

        The Feature build needs every listing's full calendar to plan its
        targets but none of the bar values for that; this is the same rows,
        filter and order projected to their dates.
        """
        return self.raw_bar_sessions_by_listing(
            (listing_id,), through=through, _connection=_connection
        )[listing_id]

    def raw_close_volume_observations(
        self,
        listing_ids: tuple[str, ...],
        *,
        start: date,
        through: date,
    ) -> pa.Table:
        """Read one exact listing set's bounded raw close/volume rows in one scan."""
        if (
            not listing_ids
            or len(set(listing_ids)) != len(listing_ids)
            or any(not value for value in listing_ids)
            or start > through
        ):
            raise ValueError("market_data_ops.raw_close_volume_request_invalid")
        with self.market_reads(listings=listing_ids) as (connection, tables):
            rows: pa.Table = connection.sql(
                f"""
                SELECT listing_id, session_date, close, volume
                FROM {tables["bars"]}
                WHERE listing_id IN (SELECT unnest(?))
                  AND session_date >= ?
                  AND session_date <= ?
                ORDER BY session_date, listing_id
                """,
                params=[tuple(sorted(listing_ids)), start, through],
            ).to_arrow_table()
        return rows

    def listing_scope(
        self, manifest: UniverseManifest, *, listing_ids: Sequence[str]
    ) -> tuple[ManifestListing, ...]:
        """Resolve covered securities without asserting they are current research members.

        The caller's frozen Panel/holding authority supplies the scope. Data
        resolves identifiers only within the bound market/provider; it does not
        manufacture a larger current Universe manifest to make a consumer pass.
        """
        requested = tuple(sorted(set(listing_ids)))
        known = {item.listing_id: item for item in manifest.listings}
        missing = tuple(item for item in requested if item not in known)
        if missing:
            connection = self._connect(read_only=True)
            try:
                with (
                    closing(
                        connection.sql(
                            """
                    SELECT l.listing_id, l.display_symbol, l.mic, l.issuer_external_id,
                           p.provider_symbol
                    FROM listing l JOIN provider_symbol_mapping p ON p.listing_id = l.listing_id
                    WHERE l.market_profile_id = ? AND p.provider = ?
                      AND l.listing_id IN (SELECT unnest(?))
                    QUALIFY row_number() OVER (
                        PARTITION BY l.listing_id ORDER BY p.effective_from DESC
                    ) = 1
                    """,
                            params=[
                                manifest.profile.market_profile_id,
                                manifest.profile.provider,
                                missing,
                            ],
                        )
                    ) as relation,
                    relation.to_arrow_reader(_RAW_BAR_READ_ROWS) as reader,
                ):

                    def publish(row: tuple[Any, ...]) -> ManifestListing:
                        return ManifestListing(
                            listing_id=str(row[0]),
                            symbol=str(row[1]),
                            mic=str(row[2]),
                            issuer_external_id=str(row[3]) if row[3] is not None else None,
                            provider_symbol=str(row[4]),
                        )

                    known.update(
                        (item.listing_id, item) for item in _read_market_records(reader, publish)
                    )
            finally:
                connection.close()
        if not requested or set(requested) - known.keys():
            raise ValueError("market_data.covered_listing_identity_unavailable")
        return tuple(known[item] for item in requested)

    def execution_source_watermark(
        self,
        manifest: UniverseManifest,
        *,
        through: date,
        listing_ids: Sequence[str] | None = None,
    ) -> dict[str, object]:
        """Return payload-free source state for causal-outcome exact reuse.

        Keep the published writer's coverage and the append-only revision counts in the legacy
        identity. A correction reapplied after a revert moves the writer's reapplication record
        even when the revision journal already holds that transition. The immutable outcome
        manifest still proves the exact rows consumed at publication. While the Market writer's
        revision is unchanged the watermark read at it is reused, as the maintenance fingerprint
        is; a full proof or a workspace without that revision reads it again.
        """
        manifest_listing_ids = tuple(sorted(item.listing_id for item in manifest.listings))
        listing_ids = (
            tuple(item.listing_id for item in self.listing_scope(manifest, listing_ids=listing_ids))
            if listing_ids is not None
            else manifest_listing_ids
        )
        generation = (
            None
            if full_proof()
            else market_snapshots.writer_revision(self.database, manifest.profile.market_profile_id)
        )
        key = (self.path, self._universe_cutoff_us, manifest.revision_sha256, listing_ids, through)
        held = _SOURCE_WATERMARKS.get(key) if generation is not None else None
        if held is not None and held[0] == generation:
            return dict(held[1])
        value = self._read_source_watermark(manifest, through, listing_ids, manifest_listing_ids)
        if (
            generation is not None
            and market_snapshots.writer_revision(self.database, manifest.profile.market_profile_id)
            == generation
        ):
            _SOURCE_WATERMARKS[key] = (generation, value)
        return dict(value)

    def _read_source_watermark(
        self,
        manifest: UniverseManifest,
        through: date,
        listing_ids: tuple[str, ...],
        manifest_listing_ids: tuple[str, ...],
    ) -> dict[str, object]:
        """Read the source watermark from the published coverage and the revision journals."""
        with self.database.read_transaction(bind_relations=False) as connection:
            indexed = market_snapshots.enabled(connection)
            published = market_snapshots.recorded_source_counts(
                connection, self.path, listing_ids, through, indexed=indexed
            )
            if published is None:
                with span("read", "market_watermark_without_writer_keys"):
                    raw, actions = self._physical_source_counts(
                        connection, listing_ids, through, indexed=indexed
                    )
            else:
                raw, actions = published
            bar_revision = storage.first(
                connection.execute(
                    """
                SELECT count(*), max(observed_at)
                FROM bar_revision
                WHERE listing_id IN (SELECT unnest(?)) AND session_date <= ?
                """,
                    [listing_ids, through],
                )
            )
            action_revision = storage.first(
                connection.execute(
                    """
                SELECT count(*), max(observed_at)
                FROM corporate_action_revision
                WHERE listing_id IN (SELECT unnest(?)) AND effective_date <= ?
                """,
                    [listing_ids, through],
                )
            )
            rebased = watermark(connection, listing_ids)
            reapplied = market_snapshots.source_reapplications(connection, listing_ids, through)
        values = {
            "manifest_revision": manifest.revision_sha256,
            "through": through,
            "listing_count": len(listing_ids),
            "raw_row_count": int(raw[0]),
            "raw_first_session": raw[1],
            "raw_last_session": raw[2],
            "raw_listing_count": int(raw[3]),
            "bar_revision_count": int(bar_revision[0]),
            "bar_revision_latest_observed_at": bar_revision[1],
            "action_row_count": int(actions[0]),
            "action_first_session": actions[1],
            "action_last_session": actions[2],
            "action_revision_count": int(action_revision[0]),
            "action_revision_latest_observed_at": action_revision[1],
            **rebased,
        }
        if reapplied:
            values["source_reapplications_hash"] = _canonical_hash(reapplied)
        if listing_ids != manifest_listing_ids:
            values["coverage_listing_set_hash"] = _canonical_hash(listing_ids)
        return {**values, "watermark_hash": _canonical_hash(values)}

    def _physical_source_counts(
        self,
        connection: duckdb.DuckDBPyConnection,
        listing_ids: Sequence[str],
        through: date,
        *,
        indexed: bool,
    ) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
        """The compatibility path for a physical or partly published workspace."""
        raw_table = market_snapshots.pending_table(self.path, "raw_daily_bar_current")
        action_table = market_snapshots.pending_table(self.path, "corporate_action_current")
        if indexed:
            # Pending bodies override the selected writer keys at their full source key.
            bars = "listing_id, provider, session_date"
            events = "listing_id, provider, effective_date, action_kind"
            versions = market_snapshots.VERSIONS
            anchor = market_snapshots.ANCHOR
            raw_table = f"""(
                SELECT {bars} FROM {raw_table}
                UNION SELECT listing_id, provider, day FROM {versions}
                WHERE world_table = 'raw_bar' AND EXISTS (FROM {anchor})
            )"""
            action_table = f"""(
                SELECT {events} FROM {action_table}
                UNION SELECT listing_id, provider, day, action_key FROM {versions}
                WHERE world_table = 'corporate_action' AND EXISTS (FROM {anchor})
            )"""
        raw = storage.first(
            connection.execute(
                f"""
            SELECT count(*), min(session_date), max(session_date),
                   count(DISTINCT listing_id)
            FROM {raw_table}
            WHERE listing_id IN (SELECT unnest(?)) AND session_date <= ?
            """,
                [listing_ids, through],
            )
        )
        actions = storage.first(
            connection.execute(
                f"""
            SELECT count(*), min(effective_date), max(effective_date)
            FROM {action_table}
            WHERE listing_id IN (SELECT unnest(?)) AND effective_date <= ?
            """,
                [listing_ids, through],
            )
        )
        return raw, actions

    def _listings(self, sql: str, args: Sequence[object]) -> list[str]:
        """The listing ids a workspace query names: a manifest's members, a reference's."""
        with self._connect(read_only=True) as connection:
            return connection.execute(sql, args).fetchnumpy()["listing_id"].tolist()

    def _session_range(self, listing_ids: Sequence[str]) -> tuple[date, date] | None:
        """The session range of the listings' bars, through ``market_reads``."""
        with self.market_reads(listings=listing_ids) as (connection, tables):
            row = storage.first(
                connection.execute(
                    f"SELECT min(session_date), max(session_date) FROM {tables['bars']}"
                    " WHERE listing_id IN (SELECT unnest(?::VARCHAR[]))",
                    [list(listing_ids)],
                )
            )
        return (row[0], row[1]) if row and row[0] is not None and row[1] is not None else None

    def _members(self, manifest: UniverseManifest) -> list[str]:
        """A manifest's member listings, as the workspace records them."""
        return self._listings(
            "SELECT listing_id FROM universe_manifest_listing WHERE manifest_id = ?",
            [manifest.manifest_id],
        )

    def manifest_raw_range(self, manifest: UniverseManifest) -> tuple[date, date] | None:
        """Return the canonical session range covered by one manifest."""
        return self._session_range(self._members(manifest))

    def listing_raw_ranges(
        self, listing_ids: Sequence[str], *, through: date | None = None
    ) -> dict[str, tuple[date, date]]:
        """Read local coverage for a frozen listing set in one scan.

        Bounded by ``through`` when given; the whole held history otherwise
        (a listing with no bars is absent from the answer).
        """
        if not listing_ids:
            return {}
        with self.market_reads(listings=listing_ids) as (connection, tables):
            rows = connection.execute(
                f"""
                SELECT listing_id, min(session_date) AS first, max(session_date) AS last
                FROM {tables["bars"]}
                WHERE listing_id IN (SELECT unnest(?)) AND (? IS NULL OR session_date <= ?)
                GROUP BY listing_id ORDER BY listing_id
                """,
                [list(listing_ids), through, through],
            ).fetchnumpy()
        return dict(
            zip(
                rows["listing_id"].tolist(),
                zip(
                    rows["first"].astype("datetime64[D]").tolist(),
                    rows["last"].astype("datetime64[D]").tolist(),
                    strict=True,
                ),
                strict=True,
            )
        )

    def manifest_raw_through(self, manifest: UniverseManifest) -> date | None:
        """Return the latest session covered by every listing in a manifest."""
        members = self._members(manifest)
        with self.market_reads(listings=members) as (connection, tables):
            row = storage.first(
                connection.execute(
                    f"""
                SELECT min(latest_session)
                FROM (
                    SELECT member.listing_id, max(bar.session_date) AS latest_session
                    FROM unnest(?::VARCHAR[]) AS member(listing_id)
                    LEFT JOIN {tables["bars"]} AS bar USING (listing_id)
                    GROUP BY member.listing_id
                )
                """,
                    [members],
                )
            )
        return row[0] if row is not None and row[0] is not None else None

    def manifest_provider_adjusted_through(self, manifest: UniverseManifest) -> date | None:
        """Return provider Adj Close coverage shared by every manifest listing.

        Raw bars alone do not make the desktop feature authority current.  This
        query follows each listing's latest provider mapping so a stale row
        from a superseded provider cannot make maintenance look complete.
        """
        members = self._members(manifest)
        with self.market_reads(listings=members) as (connection, tables):
            row = storage.first(
                connection.execute(
                    f"""
                WITH current_provider AS (
                    SELECT listing_id, provider,
                           row_number() OVER (
                               PARTITION BY listing_id ORDER BY effective_from DESC
                           ) AS provider_rank
                    FROM {tables["mappings"]}
                ), listing_coverage AS (
                    SELECT member.listing_id,
                           max(adjusted.session_date) AS latest_session
                    FROM unnest(?::VARCHAR[]) AS member(listing_id)
                    LEFT JOIN current_provider AS provider
                      ON provider.listing_id = member.listing_id
                     AND provider.provider_rank = 1
                    LEFT JOIN {tables["adjusted"]} AS adjusted
                      ON adjusted.listing_id = member.listing_id
                     AND adjusted.provider = provider.provider
                    GROUP BY member.listing_id
                )
                SELECT min(latest_session) FROM listing_coverage
                """,
                    [members],
                )
            )
        return row[0] if row is not None and row[0] is not None else None

    def market_reference_raw_range(self, reference_id: str) -> tuple[date, date] | None:
        """Return a reference's raw coverage without exposing its listing identity."""
        return self._session_range(
            self._listings(
                "SELECT listing_id FROM market_reference_current WHERE reference_id = ?",
                [reference_id],
            )
        )

    def actions(
        self,
        listing_id: str,
        *,
        cutoff_us: int = world_reads.LATEST,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> tuple[CorporateActionEvent, ...]:
        """Read the current corporate-action observations for one listing.

        Args:
            listing_id: Durable listing identity.
            _connection: Existing read connection for a larger transaction.

        Returns:
            Active action observations in effective-date order.

        """
        with self.market_reads(_connection, cutoff_us=cutoff_us, listings=(listing_id,)) as (
            connection,
            tables,
        ):
            return self._provider_actions(connection, (listing_id,), tables)[listing_id][1]

    def actions_by_listing(
        self,
        listing_ids: Sequence[str],
        *,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, tuple[CorporateActionEvent, ...]]:
        """``actions`` of many listings in one read, each under its latest provider mapping.

        Args:
            listing_ids: Durable listing identities; each answers, empty without actions.
            _connection: Existing read connection for a larger transaction.

        Returns:
            Each listing's active action observations in effective-date order.

        Raises:
            ValueError: A listing has no provider mapping, as ``actions`` refuses it.
        """
        scope = list(listing_ids)
        with self.market_reads(_connection, listings=scope) as (connection, tables):
            read = self._provider_actions(connection, scope, tables)
        return {listing_id: actions for listing_id, (_provider, actions) in read.items()}

    def raw_market(self, listing_ids: Sequence[str], *, first: date, through: date) -> RawMarket:
        """``raw_bar_tables`` and ``actions_by_listing`` from one snapshot, with its revision, so
        a refresh between the two can never pair one revision's bars with another's actions.

        Args:
            listing_ids: Durable listing identities; each answers, empty without rows.
            first: The first session of the bars.
            through: The last session of the bars and of what the revision counts.

        Raises:
            ValueError: A listing has no provider mapping, as ``actions`` refuses it.
        """
        scope = list(listing_ids)
        with self.market_reads(listings=scope) as (connection, tables):
            bars = self._raw_bar_tables(
                connection, dict.fromkeys(scope, first), through=through, tables=tables
            )
            read = self._provider_actions(connection, scope, tables)
            held = "listing_id IN (SELECT unnest(?))"
            corrections = storage.first(
                connection.execute(
                    f"SELECT b.told, b.newest, a.told, a.newest FROM (SELECT count(*) AS told,"
                    f" max(observed_at) AS newest FROM {tables['bar_revisions']}"
                    f" WHERE {held} AND session_date <= ?) b, (SELECT count(*) AS told,"
                    f" max(observed_at) AS newest FROM {tables['action_revisions']}"
                    f" WHERE {held} AND effective_date <= ?) a",
                    [scope, through, scope, through],
                )
            )
        return RawMarket(
            bars,
            {listing: actions for listing, (_provider, actions) in read.items()},
            _canonical_hash([str(value) for value in corrections]),
        )

    @staticmethod
    def _provider_actions(
        connection: duckdb.DuckDBPyConnection,
        scope: Sequence[str],
        tables: Mapping[str, str],
    ) -> dict[str, tuple[str, tuple[CorporateActionEvent, ...]]]:
        """Each listing's selected provider and its ``actions`` under it, on a read already
        open, by its relations' names, in one statement."""

        def action(row: tuple[Any, ...]) -> tuple[str, str, CorporateActionEvent | None]:
            listing_id, provider, held, *values = row
            if provider is None:
                raise ValueError("listing has no provider mapping")
            return (
                listing_id,
                provider,
                CorporateActionEvent(listing_id, provider, *values) if held else None,
            )

        providers: dict[str, str] = {}
        events: dict[str, list[CorporateActionEvent]] = {listing_id: [] for listing_id in scope}
        with _market_records(
            connection,
            _selected_provider_sql(tables["mappings"])
            + f"""
            SELECT selected.listing_id, selected.provider, action.listing_id IS NOT NULL,
                   action.effective_date, action.action_kind,
                   action.new_shares_per_old_share, action.cash_amount, action.provisional,
                   action.provenance
            FROM selected_provider AS selected
            LEFT JOIN {tables["actions"]} AS action
              ON action.listing_id = selected.listing_id
             AND action.provider = selected.provider
             AND action.status = 'ACTIVE'
            ORDER BY selected.listing_id, action.effective_date, action.action_kind
            """,
            [list(scope)],
            action,
        ) as records:
            for listing_id, provider, event in records:
                providers[listing_id] = provider
                if event is not None:
                    events[listing_id].append(event)
        return {
            listing_id: (providers[listing_id], tuple(values))
            for listing_id, values in events.items()
        }

    def _active_action_set_hash(
        self,
        listing_id: str,
        *,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> str:
        """Return the exact active corporate-action identity for one listing."""
        return self._action_set_digest(
            listing_id, self.actions(listing_id, _connection=_connection)
        )

    def _action_set_digest(self, listing_id: str, actions: Sequence[CorporateActionEvent]) -> str:
        inputs = tuple(
            (
                item.listing_id,
                item.provider,
                item.effective_date,
                item.action_kind,
                _evidence_number(item.new_shares_per_old_share),
                _evidence_number(item.cash_amount),
                item.provisional,
                item.provenance,
            )
            for item in actions
        )
        return stage_digest(
            (self.path, "action set", listing_id), inputs, lambda _: action_set_hash(actions)
        )

    def _adjusted_evidence_digest(
        self,
        listing_id: str,
        provider: str,
        history_start: date,
        history_end: date,
        points: Sequence[ProviderAdjustedClosePoint],
    ) -> str:
        """Read the digest at the point-based market reference boundary."""
        return self._adjusted_evidence_column_digest(
            listing_id,
            provider,
            history_start,
            history_end,
            pa.array([point.session_date for point in points], pa.date32()),
            pa.array([point.adjusted_close for point in points], pa.float64()),
        )

    def _adjusted_evidence_column_digest(
        self,
        listing_id: str,
        provider: str,
        history_start: date,
        history_end: date,
        days: pa.Array,
        closes: pa.Array,
    ) -> str:
        wire = provider_adjusted_close_column_wire(listing_id, provider, days, closes)
        return stage_digest(
            (self.path, "adjusted audit", listing_id, provider, history_start, history_end),
            wire,
            blake3_digest,
        )

    @staticmethod
    def _provider_for_listing(
        connection: duckdb.DuckDBPyConnection,
        listing_id: str,
        tables: Mapping[str, str] = world_reads.WORKSPACE,
    ) -> str:
        row = storage.first(
            connection.execute(
                f"""
            SELECT provider FROM {tables["mappings"]}
            WHERE listing_id = ? ORDER BY effective_from DESC LIMIT 1
            """,
                [listing_id],
            )
        )
        if row is None:
            raise ValueError("listing has no provider mapping")
        return str(row[0])

    def revision_count(self, listing_id: str) -> int:
        """Count stored raw-bar revisions for one listing."""
        return self._listing_rows("bar_revision", listing_id)

    def _listing_rows(self, table: str, listing_id: str) -> int:
        with self._connect(read_only=True) as connection:
            sql = f"SELECT count(*) FROM {table} WHERE listing_id = ?"
            return int(storage.first(connection.execute(sql, [listing_id]))[0])

    def maintenance_revision_fingerprint(
        self, manifest: UniverseManifest, *, listing_ids: Sequence[str] | None = None
    ) -> str:
        """Reuse the journal proof while the Market writer's revision and the scope agree."""
        selected = tuple(listing_ids) if listing_ids is not None else None
        profile = manifest.profile.market_profile_id
        generation = (
            None if full_proof() else market_snapshots.writer_revision(self.database, profile)
        )
        key = (self.path, self._universe_cutoff_us, manifest.revision_sha256, selected, generation)
        if generation is not None and (held := _MAINTENANCE_FINGERPRINTS.get(key)) is not None:
            return held
        value = self._read_maintenance_revision(manifest, selected)
        if (
            generation is not None
            and market_snapshots.writer_revision(self.database, profile) == generation
        ):
            _MAINTENANCE_FINGERPRINTS[key] = value
        return value

    def _read_maintenance_revision(
        self, manifest: UniverseManifest, listing_ids: tuple[str, ...] | None
    ) -> str:
        """One metadata scan of governed revision journals, including same-day corrections."""
        source = self.execution_source_watermark(
            manifest, through=date.max, listing_ids=listing_ids
        )
        listing_ids = (
            tuple(listing_ids)
            if listing_ids is not None
            else tuple(item.listing_id for item in manifest.listings)
        )
        connection = self._connect(read_only=True)
        try:
            adjusted = connection.execute(
                "SELECT listing_id, count(*) AS revisions, max(observed_at) AS last_observed "
                "FROM provider_adjusted_series_revision "
                "WHERE listing_id IN (SELECT unnest(?)) "
                "GROUP BY listing_id ORDER BY listing_id",
                [listing_ids],
            ).fetchnumpy()
            revisions = list(
                zip(
                    adjusted["listing_id"],
                    adjusted["revisions"].astype(object),
                    adjusted["last_observed"].astype("datetime64[us]").astype(object),
                    strict=True,
                )
            )
            return _canonical_hash({"source": source, "adjusted_revisions": revisions})
        finally:
            connection.close()

    def action_revision_count(self, listing_id: str) -> int:
        """Count stored corporate-action revisions for one listing."""
        return self._listing_rows("corporate_action_revision", listing_id)

    def record_remediation_execution(
        self, proposal_hash: str, option_id: str, *, executed_at: datetime
    ) -> bool:
        """Record one remediation execution and report whether it was new.

        Args:
            proposal_hash: Identity of the accepted remediation proposal.
            option_id: Selected deterministic remediation option.
            executed_at: Execution time recorded with the receipt.

        Returns:
            ``True`` if this execution was first recorded.

        """
        executed_at = _utc_naive(executed_at)
        connection = self._connect()
        try:
            exists = storage.first(
                connection.execute(
                    "SELECT 1 FROM remediation_execution WHERE proposal_hash = ?", [proposal_hash]
                )
            )
            if exists is not None:
                return False
            connection.execute(
                "INSERT INTO remediation_execution VALUES (?, ?, ?)",
                [proposal_hash, option_id, executed_at],
            )
            return True
        finally:
            connection.close()

    def remediation_count(self) -> int:
        """Count recorded remediation executions."""
        with self._connect(read_only=True) as connection:
            return int(
                storage.first(connection.execute("SELECT count(*) FROM remediation_execution"))[0]
            )

    def prove_atomic_rollback(self, listing_id: str) -> None:
        """Fixture-only proof that a failed batch cannot leave a quality update behind."""
        connection = self._connect()
        try:
            before = storage.first(
                connection.execute(
                    "SELECT quality_state FROM data_quality WHERE listing_id = ?", [listing_id]
                )
            )[0]
            row = storage.first(
                connection.execute(
                    """
                SELECT listing_id, provider, session_date, open, high, low, close, volume,
                       payload_hash, observed_at
                FROM raw_daily_bar_current WHERE listing_id = ? LIMIT 1
                """,
                    [listing_id],
                )
            )
            assert row is not None
            try:
                with storage.transaction(connection):
                    connection.execute(
                        "UPDATE data_quality SET quality_state = 'DATA_UNREADY'"
                        " WHERE listing_id = ?",
                        [listing_id],
                    )
                    connection.execute(
                        """
                    INSERT INTO raw_daily_bar_current (
                        listing_id, provider, session_date, open, high, low, close, volume,
                        payload_hash, observed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                        list(row),
                    )
            except duckdb.ConstraintException:
                pass  # the owner rolled the failed transaction back
            else:
                raise AssertionError("duplicate raw bar unexpectedly committed")
            after = storage.first(
                connection.execute(
                    "SELECT quality_state FROM data_quality WHERE listing_id = ?", [listing_id]
                )
            )[0]
            if before != after:
                raise AssertionError("failed transaction changed data_quality")
        finally:
            connection.close()

    def prove_same_issuer_can_have_multiple_listings(self, market_profile_id: str) -> None:
        """Fixture-only proof that issuer identifiers are never the listing primary key."""
        connection = self._connect()
        try:
            with storage.transaction(connection) as held:
                connection.execute(
                    "INSERT INTO listing VALUES"
                    " ('fixture-listing-class-a', $1, 'FIXTUREA', 'XNAS', 'SEC:0000123456'),"
                    " ('fixture-listing-class-b', $1, 'FIXTUREB', 'XNYS', 'SEC:0000123456')",
                    [market_profile_id],
                )
                count = storage.first(
                    connection.execute(
                        "SELECT count(*) FROM listing WHERE issuer_external_id = ?",
                        ["SEC:0000123456"],
                    )
                )[0]
                if count != 2:
                    raise AssertionError("issuer identity collapsed distinct listings")
                held.discard()  # a proof: nothing it wrote is kept
        finally:
            connection.close()
