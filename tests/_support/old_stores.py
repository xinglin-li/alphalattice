"""A workspace's market store as the releases before 0.3.3 left it, for the road it comes by.

`data_quality`, the five tables of a list's updates, the six of its inputs' decisions and the five
of its Panels are written as those releases wrote them; every other table is one today's product
still makes, so a store of theirs is one of ours with these beside them."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager, nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
from pyarrow import parquet

from alphalattice.control.product_host.composition.research_workspace import (
    initialize_research_workspace,
    named_workspace_id,
)
from alphalattice.control.workspace_runtime.database import (
    ASKED_NAMES_DATABASE_FILENAME,
    WorkspaceDatabase,
)
from alphalattice.foundation.data_layer import carried_record, history
from alphalattice.foundation.data_layer.history_runtime import held, workspace_on_log
from alphalattice.foundation.data_layer.store_move import MovedFamily, Moving
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.market_data_ops.storage import market_snapshots, world
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from tests.workspace_maintenance.acquisition_manifest import NOW, acquisition_manifest

DATA_QUALITY = """
    CREATE TABLE data_quality (
        listing_id VARCHAR PRIMARY KEY,
        latest_session DATE,
        quality_state VARCHAR NOT NULL,
        summary VARCHAR NOT NULL,
        updated_at TIMESTAMP NOT NULL
    )
"""
LIST_UPDATES = """
    CREATE TABLE workspace_data_update_receipt (
        plan_hash VARCHAR PRIMARY KEY, receipt_hash VARCHAR NOT NULL,
        receipt_json VARCHAR NOT NULL, published_at TIMESTAMP NOT NULL
    );
    CREATE TABLE workspace_maintenance_cycle (
        cycle_id VARCHAR PRIMARY KEY, request_hash VARCHAR NOT NULL UNIQUE,
        request_json VARCHAR NOT NULL, phase VARCHAR NOT NULL, status VARCHAR NOT NULL,
        change_set_json VARCHAR, effect_receipts_json VARCHAR NOT NULL,
        retry_after_at TIMESTAMP, failure_code VARCHAR,
        transport_workers INTEGER NOT NULL DEFAULT 4,
        created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL
    );
    CREATE TABLE workspace_maintenance_event (
        event_id VARCHAR PRIMARY KEY, cycle_id VARCHAR NOT NULL, sequence BIGINT NOT NULL,
        kind VARCHAR NOT NULL, details_json VARCHAR NOT NULL,
        recorded_at TIMESTAMP NOT NULL, UNIQUE(cycle_id, sequence)
    );
    CREATE TABLE action_audit_chain_receipt (
        receipt_hash VARCHAR PRIMARY KEY, listing_id VARCHAR NOT NULL,
        provider VARCHAR NOT NULL, audit_scope VARCHAR NOT NULL,
        previous_receipt_hash VARCHAR, full_anchor_receipt_hash VARCHAR NOT NULL,
        covered_through_session DATE NOT NULL, receipt_json VARCHAR NOT NULL,
        observed_at TIMESTAMP NOT NULL
    );
    CREATE TABLE data_remediation_failure_receipt (
        receipt_hash VARCHAR PRIMARY KEY, maintenance_id VARCHAR NOT NULL,
        case_token VARCHAR, failure_code VARCHAR NOT NULL,
        receipt_json VARCHAR NOT NULL, observed_at TIMESTAMP NOT NULL
    )
"""
LIST_DECISIONS = """
    CREATE TABLE listing_quarantine (
        quarantine_hash VARCHAR PRIMARY KEY, candidate_manifest_revision VARCHAR NOT NULL,
        listing_id VARCHAR NOT NULL, reason_codes_json VARCHAR NOT NULL,
        evidence_hash VARCHAR NOT NULL, agent_proposal_hash VARCHAR,
        execution_receipt_hash VARCHAR NOT NULL, recheck_after_at TIMESTAMP NOT NULL,
        lifecycle VARCHAR NOT NULL, created_at TIMESTAMP NOT NULL, cleared_at TIMESTAMP,
        qualification_receipt_hash VARCHAR, effective_session DATE,
        cleared_effective_session DATE, continued_from_quarantine_hash VARCHAR,
        continuation_json VARCHAR, withdrawal_json VARCHAR
    );
    CREATE TABLE feature_input_agent_case (
        case_token VARCHAR PRIMARY KEY, manifest_revision VARCHAR NOT NULL,
        case_kind VARCHAR NOT NULL, failure_code VARCHAR NOT NULL,
        evidence_hash VARCHAR NOT NULL, listing_ids_json VARCHAR NOT NULL,
        option_catalog_hash VARCHAR NOT NULL, rediagnosis_count INTEGER NOT NULL,
        lifecycle VARCHAR NOT NULL, created_at TIMESTAMP NOT NULL, case_json VARCHAR,
        case_record_hash VARCHAR, resolution_json VARCHAR, resolution_hash VARCHAR
    );
    CREATE TABLE feature_input_provider_deferred (
        deferred_retry_id VARCHAR PRIMARY KEY, manifest_revision VARCHAR NOT NULL,
        provider VARCHAR NOT NULL, failure_code VARCHAR NOT NULL,
        affected_listing_ids_json VARCHAR NOT NULL, retry_after_at TIMESTAMP NOT NULL,
        observed_workers INTEGER NOT NULL, next_workers INTEGER NOT NULL,
        evidence_hash VARCHAR NOT NULL, policy_hash VARCHAR NOT NULL,
        lifecycle VARCHAR NOT NULL, created_at TIMESTAMP NOT NULL, resolved_at TIMESTAMP
    );
    CREATE TABLE feature_input_admission (
        admission_hash VARCHAR PRIMARY KEY, candidate_manifest_revision VARCHAR NOT NULL,
        research_manifest_id VARCHAR NOT NULL, research_manifest_revision VARCHAR NOT NULL,
        quality_policy_hash VARCHAR NOT NULL, temporal_identity_hash VARCHAR NOT NULL,
        market_as_of_session DATE NOT NULL, knowledge_cutoff_at TIMESTAMP NOT NULL,
        admitted_listing_count INTEGER NOT NULL, quarantined_listing_count INTEGER NOT NULL,
        admission_json VARCHAR NOT NULL, created_at TIMESTAMP NOT NULL
    );
    CREATE TABLE feature_input_candidate_binding (
        market_profile_id VARCHAR PRIMARY KEY, candidate_manifest_id VARCHAR NOT NULL,
        candidate_manifest_revision VARCHAR NOT NULL, observed_at TIMESTAMP NOT NULL
    );
    CREATE TABLE feature_input_delegation (
        grant_hash VARCHAR PRIMARY KEY, case_token VARCHAR NOT NULL,
        preparation_task_id VARCHAR NOT NULL, document_json VARCHAR NOT NULL,
        document_hash VARCHAR NOT NULL, revoked_at TIMESTAMP
    )
"""
LIST_PANELS = """
    CREATE TABLE panel_materialization_receipt (
        receipt_hash VARCHAR PRIMARY KEY, market_profile_id VARCHAR NOT NULL,
        manifest_revision VARCHAR NOT NULL, sector_revision VARCHAR NOT NULL,
        catalog_hash VARCHAR NOT NULL, spy_revision VARCHAR NOT NULL,
        policy_hash VARCHAR NOT NULL, panel_binding_hash VARCHAR NOT NULL,
        panel_content_hash VARCHAR NOT NULL, history_start DATE NOT NULL,
        as_of_session DATE NOT NULL, row_count BIGINT NOT NULL,
        availability_count BIGINT NOT NULL, admission_summary_json VARCHAR NOT NULL,
        temporal_risk_json VARCHAR NOT NULL, source_state_hash VARCHAR NOT NULL,
        temporal_identity_hash VARCHAR, knowledge_cutoff_at TIMESTAMP,
        observed_at TIMESTAMP NOT NULL
    );
    CREATE TABLE active_feature_panel_binding (
        market_profile_id VARCHAR PRIMARY KEY, manifest_revision VARCHAR NOT NULL,
        sector_revision VARCHAR NOT NULL, catalog_hash VARCHAR NOT NULL,
        spy_revision VARCHAR NOT NULL, policy_hash VARCHAR NOT NULL,
        panel_hash VARCHAR NOT NULL, panel_binding_hash VARCHAR, panel_content_hash VARCHAR,
        history_start DATE, as_of_session DATE, materialization_receipt_hash VARCHAR,
        admission_summary_hash VARCHAR, temporal_risk_hash VARCHAR,
        temporal_identity_hash VARCHAR, source_state_hash VARCHAR,
        knowledge_cutoff_at TIMESTAMP, activated_at TIMESTAMP NOT NULL
    );
    CREATE TABLE feature_panel_snapshot_manifest (
        snapshot_hash VARCHAR PRIMARY KEY, panel_binding_hash VARCHAR,
        panel_content_hash VARCHAR NOT NULL, manifest_uri VARCHAR NOT NULL,
        metadata_hash VARCHAR NOT NULL, history_start DATE NOT NULL,
        as_of_session DATE NOT NULL, knowledge_cutoff_at TIMESTAMP,
        temporal_identity_hash VARCHAR, active_listing_count INTEGER NOT NULL,
        chunk_count INTEGER NOT NULL, lifecycle VARCHAR NOT NULL DEFAULT 'ACTIVE',
        lifecycle_reason VARCHAR, lifecycle_updated_at TIMESTAMP,
        physical_availability VARCHAR NOT NULL DEFAULT 'AVAILABLE', eviction_plan_hash VARCHAR,
        created_at TIMESTAMP NOT NULL
    );
    CREATE TABLE panel_cross_section_availability (
        cross_section_identity VARCHAR NOT NULL, catalog_hash VARCHAR NOT NULL,
        policy_hash VARCHAR NOT NULL, session_date DATE NOT NULL, factor_id VARCHAR NOT NULL,
        universe_size INTEGER NOT NULL, computed_count INTEGER NOT NULL,
        coverage DOUBLE NOT NULL, sector_counts_json VARCHAR NOT NULL, winsor_lower DOUBLE,
        winsor_upper DOUBLE, residual_median DOUBLE, residual_mad DOUBLE,
        status VARCHAR NOT NULL, reason VARCHAR, panel_binding_hash VARCHAR NOT NULL,
        small_sector_warning BOOLEAN NOT NULL, small_sector_names_json VARCHAR NOT NULL,
        availability_hash VARCHAR NOT NULL, materialization_receipt_hash VARCHAR NOT NULL,
        PRIMARY KEY ( cross_section_identity, catalog_hash, policy_hash, session_date,
        factor_id )
    );
    CREATE TABLE panel_cross_section_availability_revision (
        revision_id VARCHAR PRIMARY KEY, cross_section_identity VARCHAR NOT NULL,
        catalog_hash VARCHAR NOT NULL, policy_hash VARCHAR NOT NULL, session_date DATE NOT NULL,
        factor_id VARCHAR NOT NULL, prior_availability_hash VARCHAR NOT NULL,
        next_availability_hash VARCHAR NOT NULL, materialization_receipt_hash VARCHAR NOT NULL,
        observed_at TIMESTAMP NOT NULL
    )
"""
_AT = round(NOW.timestamp() * 1_000_000)
_ASKED = '{"market_profile_id":"us-current-index-research","target_market_session":"2026-07-31"}'
UPDATES: dict[str, list[tuple[object, ...]]] = {
    "workspace_maintenance_cycle": [
        *[("done", "a", _ASKED, "completed", "noop", None, "[]", None, None, 4, _AT, _AT + 2)],
        *[("ran", "b", _ASKED, "market_data", "running", None, "[]", None, None, 4, _AT, _AT + 1)],
    ],
    "workspace_maintenance_event": [
        ("1", "done", 1, "workspace_maintenance.admitted", '{"request_hash":"a"}', _AT)
    ],
    "action_audit_chain_receipt": [
        ("full", "listing-aapl", "fixture", "full", None, "full", "2026-07-31", "{}", _AT)
    ],
    "data_remediation_failure_receipt": [("failed", "m", None, "stopped", "{}", _AT)],
    "workspace_data_update_receipt": [("plan", "told", "{}", _AT)],
}
"""One row or two of each, their times in microseconds."""
TOLD = {
    "maintenance.admitted": 2,
    "maintenance.settled": 1,
    "maintenance.moved": 1,
    "maintenance.noted": 1,
    "action_audit.received": 1,
    "remediation.failed": 1,
    "data_update.received": 1,
}
"""The events they come to: one a row, and where each update stood."""


_DAY = "2026-07-31"
_CAUSE = ('["A_GAP"]', "evidence", None, "receipt", _AT + 9)
_NOT_ENDED = (None, None, _DAY)
_ENDED = (_AT + 3, "fit", _DAY, "2026-08-03")
_AGAIN = (None, "stands", '{"why": "again"}', None)
_THEIR_WORD = (_AT + 4, None, _DAY, "2026-08-03")
_CASE = ("list", "LISTING", "gap", "evidence", '["listing-aapl"]', "options", 0)
_KEPT = '{"effect":{"execution_receipt_hash":"receipt","status":"kept"},"receipt":{}}'
_GRANT = '{"grant_hash":"%s","issued_at":"2026-07-31T21:00:00+00:00","workspace":"C:/a folder"}'
DECISIONS: dict[str, list[tuple[object, ...]]] = {
    "listing_quarantine": [
        ("stands", "list", "listing-aapl", *_CAUSE, "ACTIVE", _AT, *_NOT_ENDED, *[None] * 4),
        (*("ended", "list", "listing-msft"), *_CAUSE, "CLEARED", _AT, *_ENDED, *[None] * 3),
        ("undated", "unheard-of", "listing-aapl", *_CAUSE, "ACTIVE", _AT + 1, *[None] * 7),
        (*("goes-on", "list", "listing-aapl"), *_CAUSE, "ACTIVE", _AT + 2, *_NOT_ENDED, *_AGAIN),
        ("first", "list", "listing-nvda", *_CAUSE, "WITHDRAWN", _AT, *_THEIR_WORD, *[None] * 3),
        (
            *("named", "list", "listing-nvda", *_CAUSE, "WITHDRAWN", _AT + 2, *_THEIR_WORD),
            *("first", '{"why": "again"}', '{"withdrawal_id": "their-word"}'),
        ),
    ],
    "feature_input_agent_case": [
        ("open", *_CASE, "OPEN", _AT, "{}", "h", None, None),
        ("waits", *_CASE, "WAITING", _AT, "{}", "h", '{"receipt":{}}', "r"),
        ("kept", *_CASE, "RESOLVED", _AT, "{}", "h", _KEPT, "r"),
        ("gone", *_CASE, "CLEARED_BY_EVIDENCE", _AT, "{}", "h", None, None),
        ("summary", *_CASE, "SUPERSEDED", _AT, None, None, None, None),
    ],
    "feature_input_provider_deferred": [
        ("now", "list", "sample", "limited", "[]", _AT + 9, 4, 2, "e", "p", "ACTIVE", _AT, None),
        ("then", "list", "sample", "limited", "[]", _AT, 4, 2, "e", "p", "RESOLVED", _AT, _AT + 1),
        ("anew", "l2", "sample", "limited", "[]", _AT, 4, 2, "e", "p", "SUPERSEDED", _AT, _AT + 1),
    ],
    "feature_input_admission": [
        ("fit", "list", "id", "left", "quality", "time", _DAY, _AT, 1, 1, "{}", _AT),
    ],
    "feature_input_candidate_binding": [("us", "id", "list", _AT)],
    "feature_input_delegation": [
        ("given", "open", "task", _GRANT % "given", "d", None),
        ("back", "kept", "task", _GRANT % "back", "d", _AT + 2),
    ],
}
"""Each way a decision stood, once; `unheard-of` is a list the workspace never held."""
TOLD |= {
    "listing.set_aside": 6,
    "listing.taken_back": 1,
    "listing.withdrawn": 2,
    "input_question.asked": 5,
    "input_question.decided": 2,
    "input_question.moved": 3,
    "input_source.put_off": 3,
    "input_source.tried_again": 2,
    "input.admitted": 1,
    "input_candidate.bound": 1,
    "input_grant.given": 2,
    "input_grant.taken_back": 1,
}


_MADE = ("list", "sectors", "catalog", "spy", "policy")
_SPAN = ("2026-07-30", _DAY)
_MEASURED = (10, 9, 0.9, '{"A":10}', -1.0, None, 0.5, 0.1, "available", None)
_PLAN = "blake3:" + "9" * 64
_OLD, _NEW, _REFUSED = (f"blake3:{digit * 64}" for digit in "123")
PANELS: dict[str, list[tuple[object, ...]]] = {
    "panel_materialization_receipt": [
        *[("r1", "us", *_MADE, "b1", "c1", *_SPAN, 20, 2, '{"n": 1}', "{}", "s", "t1", _AT, _AT)],
        *[("r2", "us", *_MADE, "b2", "c2", *_SPAN, 20, 2, "{}", "{}", "s", None, None, _AT + 5)],
    ],
    "active_feature_panel_binding": [
        ("us", *_MADE, "b1", "b1", "c1", *_SPAN, "r1", "a", "k", "t1", "s", _AT, _AT + 1),
    ],
    "feature_panel_snapshot_manifest": [
        (
            *(_NEW, None, "c1", "uri", "m", *_SPAN, _AT, "t1", 10, 1, "ACTIVE", None, None),
            *("AVAILABLE", None, _AT + 2),
        ),
        (
            *(_OLD, "b0", "c0", "uri", "m", *_SPAN, None, None, 10, 1, "SUPERSEDED"),
            *("replaced_by_newer_snapshot", _AT + 2, "EVICTED_BY_RETENTION", _PLAN, _AT),
        ),
        (
            *(_REFUSED, "b2", "c2", "uri", "m", *_SPAN, None, None, 10, 1, "QUARANTINED"),
            *("a column of one value", _AT + 9, "AVAILABLE", None, _AT + 6),
        ),
    ],
    "panel_cross_section_availability": [
        ("x", "catalog", "policy", _DAY, "mom", *_MEASURED, "b1", False, "[]", "h1", "r1"),
        ("x", "catalog", "policy", _DAY, "rev", *_MEASURED, "b2", True, '["A"]', "h3", "r2"),
        ("x", "catalog", "policy", "2026-07-30", "mom", *_MEASURED, "b9", False, "[]", "h4", "r9"),
    ],
    "panel_cross_section_availability_revision": [
        ("v", "x", "catalog", "policy", _DAY, "rev", "h2", "h3", "r2", _AT + 5),
    ],
}
"""A Panel in use, whose snapshot an older store kept no binding of; one replaced, its files let
go; one refused. Of what was measured, one row by a build since, and one by a build that came to
nothing."""
TOLD |= {
    "feature_panel.built": 2,
    "feature_panel.activated": 1,
    "feature_panel.published": 3,
    "feature_panel.moved": 2,
    "feature_panel.files_checked": 1,
}


LIST_WORK = """
CREATE TABLE current_universe_onboarding (onboarding_id VARCHAR PRIMARY KEY,
  candidate_manifest_hash VARCHAR, candidate_manifest_json VARCHAR,
  acquisition_manifest_id VARCHAR, acquisition_manifest_revision VARCHAR, history_start DATE,
  as_of_session DATE, lifecycle VARCHAR, quality_admission_hash VARCHAR,
  research_manifest_id VARCHAR, research_manifest_revision VARCHAR, created_at TIMESTAMP,
  updated_at TIMESTAMP);
CREATE TABLE current_universe_onboarding_listing (onboarding_id VARCHAR, listing_id VARCHAR,
  symbol VARCHAR, calendar_id VARCHAR, state VARCHAR, failure_code VARCHAR, raw_through DATE,
  updated_at TIMESTAMP, PRIMARY KEY (onboarding_id, listing_id));
CREATE TABLE current_universe_hydration_deferred (deferred_retry_id VARCHAR PRIMARY KEY,
  onboarding_id VARCHAR, failure_code VARCHAR, retry_after_at TIMESTAMP, observed_workers INTEGER,
  next_workers INTEGER, affected_listing_set_hash VARCHAR, transport_policy_hash VARCHAR,
  created_at TIMESTAMP, resolved_at TIMESTAMP);
CREATE TABLE current_universe_maintenance (maintenance_id VARCHAR PRIMARY KEY,
  research_manifest_id VARCHAR, research_manifest_revision VARCHAR, as_of_session DATE,
  lifecycle VARCHAR, created_at TIMESTAMP, updated_at TIMESTAMP);
CREATE TABLE current_universe_maintenance_listing (maintenance_id VARCHAR, listing_id VARCHAR,
  symbol VARCHAR, state VARCHAR, failure_code VARCHAR, raw_through DATE, change_json VARCHAR,
  updated_at TIMESTAMP, attempt_count INTEGER DEFAULT 0, retry_grant_receipt_hash VARCHAR,
  retry_grant_wait_until TIMESTAMP, retry_grant_consumed_at TIMESTAMP,
  PRIMARY KEY (maintenance_id, listing_id));
"""
FETCHED = """
CREATE TABLE onboarding_raw_stage (onboarding_id VARCHAR, ingestion_id VARCHAR,
  observed_at TIMESTAMP, listing_id VARCHAR, provider VARCHAR, session_date DATE, open DOUBLE,
  high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT);
CREATE TABLE onboarding_action_stage (onboarding_id VARCHAR, listing_id VARCHAR,
  provider VARCHAR, effective_date DATE, action_kind VARCHAR, new_shares_per_old_share DOUBLE,
  cash_amount DOUBLE, provisional BOOLEAN, provenance VARCHAR);
"""
"""What a list being taken in had fetched, until each company's audit had come."""
_CANDIDATES = '{"candidates": [{"symbol": "AAPL"}, {"symbol": "MSFT"}]}'
_TAKING = ("candidate", _CANDIDATES, "us:acquisition:list", "revision", "2016-08-03", _DAY)
_CHANGED = '{"new_sessions": ["2026-07-31"]}'
WORK: dict[str, list[tuple[object, ...]]] = {
    "current_universe_onboarding": [
        ("taken", *_TAKING, "COMPLETED", "quality", "id", "left", _AT, _AT + 5),
        ("half", *_TAKING, "RUNNING", None, None, None, _AT + 6, _AT + 7),
    ],
    "current_universe_onboarding_listing": [
        ("taken", "listing-aapl", "AAPL", "XNAS", "FEATURE_READY", None, _DAY, _AT + 4),
        ("taken", "listing-msft", "MSFT", "XNAS", "RAW_FAILED", "data.none", None, _AT + 2),
        ("half", "listing-aapl", "AAPL", "XNAS", "RAW_READY", None, _DAY, _AT + 7),
    ],
    "current_universe_hydration_deferred": [
        ("over", "taken", "data.limited", _AT + 3, 4, 2, "h", "p", _AT + 1, _AT + 3),
        ("on", "half", "data.limited", _AT + 9, 2, 1, "h", "p", _AT + 7, None),
    ],
    "current_universe_maintenance": [
        ("kept", "id", "left", _DAY, "COMPLETED", _AT + 10, _AT + 12),
        ("died", "id", "left", _DAY, "RUNNING", _AT + 13, _AT + 14),
    ],
    "current_universe_maintenance_listing": [
        ("kept", "listing-aapl", "AAPL", "UPDATED", None, _DAY, _CHANGED, _AT + 11, 1, *[None] * 3),
        (
            *("kept", "listing-msft", "MSFT", "FAILED", "data.none", None, '{"why": "none"}'),
            *(_AT + 12, 3, "receipt", _AT + 11, _AT + 12),
        ),
        ("died", "listing-aapl", "AAPL", "UPDATED", None, _DAY, _CHANGED, _AT + 14, 1, *[None] * 3),
        ("died", "listing-msft", "MSFT", "PENDING", None, None, None, _AT + 13, 2, *[None] * 3),
    ],
}
"""Each way an operation on a list stood, once: one of each kind that ended, one that had not."""
TOLD |= {"list_work.taken_over": 4, "list_work.put_off": 2, "list_work.put_off_ended": 1}


LIST_CHANGES = """
CREATE TABLE manifest_transition (transition_id VARCHAR PRIMARY KEY, market_profile_id VARCHAR,
  prior_manifest_revision VARCHAR, next_manifest_revision VARCHAR, membership_fingerprint VARCHAR,
  additions_json VARCHAR, removals_json VARCHAR, lifecycle VARCHAR, approved_at TIMESTAMP,
  activated_at TIMESTAMP, created_at TIMESTAMP, renamed_json VARCHAR, approved_by_json VARCHAR);
CREATE TABLE feature_universe_rebuild_requirement (transition_id VARCHAR PRIMARY KEY,
  prior_manifest_revision VARCHAR, next_manifest_revision VARCHAR, lifecycle VARCHAR,
  created_at TIMESTAMP, updated_at TIMESTAMP, panel_snapshot_hash VARCHAR,
  factor_result_hash VARCHAR, factor_slate_hash VARCHAR, execution_outcome_hash VARCHAR,
  foundation_hash VARCHAR, revision_marker_hash VARCHAR, failure_code VARCHAR);
CREATE TABLE universe_source_observation (observation_hash VARCHAR PRIMARY KEY,
  market_profile_id VARCHAR, observed_at TIMESTAMP, previous_observed_at TIMESTAMP,
  candidate_membership_hash VARCHAR, source_identity_hash VARCHAR, first_eligible_session DATE);
CREATE TABLE universe_waiting_list (market_profile_id VARCHAR PRIMARY KEY,
  candidate_manifest_json VARCHAR, read_on_json VARCHAR, settled BOOLEAN);
"""
_BUILT = tuple(f"blake3:{part}" for part in ("panel", "factor", "slate", "outcome", "base", "mark"))
_BY = '{"by": "the person"}'
CHANGES: dict[str, list[tuple[object, ...]]] = {
    "manifest_transition": [
        (
            *("first", "us", None, "r1", "m1", '["AAPL", "MSFT"]', "[]", "ACTIVATED"),
            *(_AT, _AT + 5, _AT, None, None),
        ),
        (
            *("renames", "us", "r1", "r1", "m2", "[]", "[]"),
            *("SOURCE_CHANGED_ACTIVE_SET_UNCHANGED", _AT + 7, _AT + 8, _AT + 6),
            *('[["FB", "META"]]', _BY),
        ),
        (
            *("begun", "us", "r1", None, "m3", '["NVDA"]', '["MSFT"]', "ONBOARDING_IN_PROGRESS"),
            *(_AT + 10, None, _AT + 9, None, _BY),
        ),
        (
            *("asked", "us", "r1", None, "m4", "[]", '["AAPL"]', "PROPOSED"),
            *(None, None, _AT + 11, None, None),
        ),
    ],
    "feature_universe_rebuild_requirement": [
        ("first", None, "r1", "FULFILLED", _AT + 5, _AT + 6, *_BUILT, None),
        ("second", "r1", "r2", "REQUIRED", _AT + 5, None, *[None] * 7),
        ("third", "r2", "r3", "RUNNING", _AT + 6, _AT + 7, *[None] * 7),
        ("fourth", "r3", "r4", "BLOCKED", _AT + 7, _AT + 8, *[None] * 6, "data.none"),
    ],
    "universe_source_observation": [
        ("o1", "us", _AT, None, "m1", "page", "2026-08-03"),
        ("o2", "us", _AT + 6, _AT, "m2", "page", "2026-08-04"),
    ],
    "universe_waiting_list": [("us", _CANDIDATES, '["2026-07-31"]', True)],
}
"""Each way a change of a list stood, what one asked of the research, two readings of the source
and a list that waits."""
TOLD |= {"list_change.proposed": 4, "list_change.approved": 3, "list_change.in_force": 2}
TOLD |= {"foundation_rebuild.required": 4, "list_source.read": 2, "list_waiting.kept": 1}
TOLD |= {f"foundation_rebuild.{kind}": 1 for kind in ("began", "fulfilled", "blocked")}


COMPANY_AUDITS = """
CREATE TABLE action_audit_receipt (receipt_hash VARCHAR PRIMARY KEY, listing_id VARCHAR,
  provider VARCHAR, manifest_revision VARCHAR, mapping_revision VARCHAR, requested_as_of DATE,
  history_start DATE, history_end DATE, raw_evidence_hash VARCHAR, action_set_hash VARCHAR,
  action_evidence_hash VARCHAR, provider_adjusted_close_evidence_hash VARCHAR,
  max_adjusted_close_difference_bps DOUBLE, adjusted_close_mismatch_count INTEGER,
  first_adjusted_close_mismatch_session DATE, diagnostic_policy_hash VARCHAR,
  observed_at TIMESTAMP);
CREATE TABLE provider_attempt (attempt_id VARCHAR PRIMARY KEY, listing_id VARCHAR,
  failure_code VARCHAR, range_start DATE, range_end DATE, outcome VARCHAR, observed_at TIMESTAMP);
CREATE TABLE remediation_execution (proposal_hash VARCHAR PRIMARY KEY, option_id VARCHAR,
  executed_at TIMESTAMP);
"""
_FOUND = ("map", _DAY, "2016-08-01", _DAY, "bars", "actions", "said", "closes", 0.1 + 0.2, 2, _DAY)
AUDITS: dict[str, list[tuple[object, ...]]] = {
    "action_audit_receipt": [
        ("made", "listing-aapl", "fixture", "r1", *_FOUND, "policy", _AT),
        ("taken-on", "listing-aapl", "fixture", "r2", *_FOUND, "policy", _AT),
        ("beside", "listing-msft", "fixture", "r1", *_FOUND, "policy", _AT),
        (
            *("window", "listing-aapl", "fixture", "r2", "map", "2026-08-03", "2026-06-19"),
            *("2026-08-03", "bars-2", "actions", "said", None, None, None, None, None, _AT + 5),
        ),
    ],
    "provider_attempt": [
        ("got-a", "listing-aapl", None, "2016-08-01", _DAY, "SUCCESS", _AT),
        ("got-m", "listing-msft", None, "2016-08-01", _DAY, "SUCCESS", _AT),
        ("no", "listing-msft", "data.none", _DAY, _DAY, "FAILURE", _AT + 5),
        ("half", "listing-aapl", None, _DAY, _DAY, "PROVISIONAL_VOLUME_ESTIMATED", _AT + 5),
    ],
    "remediation_execution": [("proposal", "refresh", _AT + 6)],
}
"""Two companies' audits, one of them taken on by a second list and one over a window alone, what
their source answered, and a remedy."""
TOLD |= {"company_audit.sealed": 3, "company_fetch.answered": 3, "remedy.executed": 1}


def keep_rows(
    connection: Any, tables: str, rows: Mapping[str, Sequence[tuple[object, ...]]]
) -> None:
    """Make these tables of an earlier release and give them these rows."""
    connection.execute(tables)
    for table, given in rows.items():
        names = connection.table(table)
        stamps = [one == "TIMESTAMP" for one in map(str, names.types)]
        values = ", ".join("make_timestamp(?::BIGINT)" if at else "?" for at in stamps)
        for row in given:
            connection.execute(f"INSERT INTO {table} VALUES ({values})", list(row))


QUALITY: dict[str, tuple[str, str, datetime]] = {
    "listing-aapl": ("QUALITY_INELIGIBLE", "TOO_FEW; A_GAP", NOW + timedelta(hours=1)),
    "listing-msft": ("READY", "validated raw payload", NOW),
}


FACTOR_DAYS = 3
"""The days the company has factor rows of."""


def old_workspace(folder: Path) -> tuple[MarketDataRepository, str]:
    """A workspace two companies stand in, one of them refused, and its id; a company asked about
    stands in its second store."""
    initialize_research_workspace(folder)
    workspace_id = named_workspace_id(folder)
    assert workspace_id is not None
    store = MarketDataRepository(folder)
    store.bootstrap(acquisition_manifest())
    history.open_history(workspace_id, "old", folder)
    try:
        with store.database.transaction() as connection:
            market_snapshots.install(connection)
        world.publish_pending(store.path, workspace_id)
    finally:
        history.release_history()
    asked = MarketDataRepository(WorkspaceDatabase(folder, filename=ASKED_NAMES_DATABASE_FILENAME))
    with asked.database.transaction() as connection:
        connection.execute(DATA_QUALITY)
        connection.execute(
            "INSERT INTO data_quality VALUES ('listing-aapl', NULL, 'READY', 'asked', ?)",
            [NOW.replace(tzinfo=None)],
        )
    with store.database.transaction() as connection:
        keep_rows(connection, LIST_UPDATES, UPDATES)
        keep_rows(connection, LIST_DECISIONS, DECISIONS)
        keep_rows(connection, LIST_PANELS, PANELS)
        keep_rows(connection, LIST_WORK, WORK)
        keep_rows(connection, LIST_CHANGES, CHANGES)
        keep_rows(connection, COMPANY_AUDITS, AUDITS)
        connection.execute(DATA_QUALITY)
        # Views over their tables, as they kept of the factor rows.
        connection.execute("CREATE VIEW quality_told AS SELECT summary FROM data_quality")
        for part in FeatureCatalogLayer.over(FeatureCatalog.load()).parts:
            hour = int(NOW.timestamp() * 1_000_000)
            days = [NOW.date() - timedelta(days=one) for one in range(FACTOR_DAYS)]
            named = part.binding.catalog_hash
            keep_factor_rows(connection, part.factor_ids, named, hour, "listing-aapl", days)
        # The oldest row of each part is over a raw input that no receipt names.
        connection.execute(
            "UPDATE feature_daily_current SET raw_input_hash = 'raw of none'"
            " WHERE session_date = ?",
            [NOW.date() - timedelta(days=FACTOR_DAYS - 1)],
        )
        for listing, (state, why, at) in QUALITY.items():
            connection.execute(
                "INSERT INTO data_quality VALUES (?, ?, ?, ?, ?)",
                [listing, NOW.date(), state, why, at.replace(tzinfo=None)],
            )
    return store, workspace_id


__all__ = [
    "AUDITS",
    "CHANGES",
    "COMPANY_AUDITS",
    "DATA_QUALITY",
    "DECISIONS",
    "FACTOR_DAYS",
    "FETCHED",
    "LIST_CHANGES",
    "LIST_DECISIONS",
    "LIST_PANELS",
    "LIST_UPDATES",
    "LIST_WORK",
    "PANELS",
    "QUALITY",
    "TOLD",
    "UPDATES",
    "WORK",
    "keep_rows",
    "old_workspace",
]


def factor_tables(factors: Sequence[str]) -> str:
    """The six tables of a workspace's factor rows, for a catalog of these factors."""
    columns = ", ".join(f'"{name}" DOUBLE' for name in factors)
    return f"""
    CREATE TABLE feature_catalog_current (
        singleton BOOLEAN PRIMARY KEY, catalog_hash VARCHAR NOT NULL,
        factor_count INTEGER NOT NULL, factor_axis_hash VARCHAR NOT NULL,
        activated_at TIMESTAMP NOT NULL
    );
    CREATE TABLE feature_input_cutoff_set (
        cutoff_set_hash VARCHAR PRIMARY KEY, input_cutoffs_json VARCHAR NOT NULL,
        factor_count INTEGER NOT NULL
    );
    CREATE TABLE feature_daily_current (
        listing_id VARCHAR NOT NULL, session_date DATE NOT NULL, catalog_hash VARCHAR NOT NULL,
        raw_input_hash VARCHAR NOT NULL, action_set_hash VARCHAR NOT NULL,
        market_reference_revision VARCHAR NOT NULL, cutoff_set_hash VARCHAR NOT NULL,
        row_hash VARCHAR NOT NULL, updated_at TIMESTAMP NOT NULL, {columns},
        source_verification_receipt_hash VARCHAR,
        PRIMARY KEY (catalog_hash, listing_id, session_date)
    );
    CREATE TABLE feature_daily_revision (
        revision_id VARCHAR PRIMARY KEY, listing_id VARCHAR NOT NULL, session_date DATE NOT NULL,
        catalog_hash VARCHAR NOT NULL, prior_row_hash VARCHAR, next_row_hash VARCHAR NOT NULL,
        revision_reason VARCHAR NOT NULL, materialization_receipt_hash VARCHAR NOT NULL,
        observed_at TIMESTAMP NOT NULL
    );
    CREATE TABLE feature_ineligibility_run (
        run_id VARCHAR PRIMARY KEY, listing_id VARCHAR NOT NULL, catalog_hash VARCHAR NOT NULL,
        factor_id VARCHAR NOT NULL, reason VARCHAR NOT NULL, first_session DATE NOT NULL,
        last_session DATE NOT NULL, first_observation_count INTEGER NOT NULL,
        observation_cap INTEGER NOT NULL, materialization_receipt_hash VARCHAR NOT NULL,
        updated_at TIMESTAMP NOT NULL
    );
    CREATE TABLE feature_materialization_receipt (
        receipt_hash VARCHAR PRIMARY KEY, listing_id VARCHAR NOT NULL, range_start DATE NOT NULL,
        range_end DATE NOT NULL, catalog_hash VARCHAR NOT NULL, raw_input_hash VARCHAR NOT NULL,
        action_set_hash VARCHAR NOT NULL, market_reference_revision VARCHAR NOT NULL,
        idempotency_key VARCHAR NOT NULL, work_status VARCHAR NOT NULL,
        coverage_summary_json VARCHAR NOT NULL, observed_at TIMESTAMP NOT NULL
    )
    """


def keep_factor_rows(
    connection: Any,
    factors: Sequence[str],
    part: str,
    hour_us: int,
    listing: str,
    days: Sequence[date],
    value: float = 1.0,
    reason: tuple[str, str, Sequence[date]] | None = None,
) -> None:
    """A build of the earlier release, begun at `hour_us`: a listing's rows of these days, every
    factor `value`, in place of those it had, with its receipt, and why one factor had no value."""
    if not connection.execute(
        "SELECT 1 FROM duckdb_tables() WHERE table_name = 'feature_daily_current'"
    ).fetchone():
        connection.execute(factor_tables(factors))
        cutoffs = "INSERT INTO feature_input_cutoff_set VALUES ('cutoffs', '{}', ?)"
        connection.execute(cutoffs, [len(factors)])
    name, hour = f"{listing}{hour_us}", "make_timestamp(?::BIGINT)"
    connection.execute(
        "INSERT INTO feature_materialization_receipt VALUES (?, ?, ?, ?, ?, ?, 'actions', 'spy', ?,"
        f" 'COMPLETED', '{{}}', {hour})",
        [name, listing, min(days), max(days), part, f"raw{name}", f"key{name}", hour_us],
    )
    marks = ", ".join("?" for _ in factors)
    for day in days:
        connection.execute(
            "INSERT OR REPLACE INTO feature_daily_current VALUES (?, ?, ?, ?, 'actions', 'spy',"
            f" 'cutoffs', ?, {hour}, {marks}, NULL)",
            [listing, day, part, f"raw{name}", f"{listing}{day}{value}", hour_us]
            + [value] * len(factors),
        )
    if reason is not None:
        factor, why, spanned = reason
        connection.execute(
            f"INSERT INTO feature_ineligibility_run VALUES (?, ?, ?, ?, ?, ?, ?, 1, 21, ?, {hour})",
            [name, listing, part, factor, why, min(spanned), max(spanned), name, hour_us],
        )


@contextmanager
def old_store(path: Path | None = None) -> Iterator[Any]:
    """An empty store of an earlier release, in memory or in a file."""
    with closing(duckdb.connect(":memory:" if path is None else path)) as connection:
        yield connection


@contextmanager
def into(folder: Path, store: Any) -> Iterator[Moving]:
    """An older store on its way into the workspace `w` of a data root of its own."""
    folder.mkdir(exist_ok=True)
    with history.own_root(folder / "data"):
        history.open_history("w", "w", folder / "w", root=folder / "data")
        try:
            workspace_on_log(folder / "w", "w", "w", folder / "data")
            port = history.store()
            assert port is not None
            yield Moving("w", folder / "moved", lambda: port, lambda: nullcontext(store))
        finally:
            history.close_history()


TOLD_SO_FAR = "SELECT count(*) FROM event WHERE type <> 'definition.registered'"


def taken(moving: Moving, family: MovedFamily) -> int:
    """How many events the log has once the store is taken in as it is now, but for the kinds it
    registers."""
    moving.folder.mkdir(exist_ok=True)
    family.carry(moving)
    family.take(moving)
    held().flush()
    return int(held().read(TOLD_SO_FAR, ())[0][0])


def left_by(root: Path, folder: Path) -> Path:
    """The folder of a workspace restored from a backup of `w` on that data root."""
    found = carried_record.read(root, "w")
    assert found is not None
    lists = folder / carried_record.FOLDER / carried_record.TABLE
    lists.mkdir(parents=True)
    for month, rows in found[1]:
        parquet.write_table(rows, lists / f"{month}.parquet")
    return folder
