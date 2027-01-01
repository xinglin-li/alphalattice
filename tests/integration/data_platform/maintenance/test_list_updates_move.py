"""An older store's list updates, asked for by every reader once they are events of the log."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, nullcontext
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.data_platform.maintenance import list_updates_move as move
from alphalattice.control.data_platform.maintenance.contracts import (
    ActionAuditChainReceipt,
    ActionAuditScope,
    DataRemediationFailureReceipt,
    MaintenancePhase,
    MaintenanceStatus,
    MaintenanceTrigger,
    MarketDataChangeSet,
    WorkspaceMaintenanceRequest,
)
from alphalattice.control.data_platform.maintenance.registry import (
    EVENTS,
    WORKER_LOST,
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.foundation.data_layer import carried_record, history
from alphalattice.foundation.data_layer.history_runtime import held, workspace_on_log
from alphalattice.foundation.data_layer.list_updates import tell
from alphalattice.foundation.data_layer.log import replay
from alphalattice.foundation.data_layer.project import differences
from alphalattice.foundation.data_layer.store_move import Moving, families, switch
from alphalattice.foundation.data_layer.upgrade import Switch
from tests._support.identity_fixtures import fixture_digest
from tests._support.old_stores import LIST_UPDATES, TOLD_SO_FAR, into, keep_rows, left_by, taken
from tests.workspace_maintenance.audit_workspace import full_action_audit_anchor

TEST_SOURCE = "src/alphalattice/control/data_platform/maintenance/list_updates_move.py"
pytestmark = pytest.mark.proves("data_platform.an_older_stores_updates_are_asked_for_as_before")
NOW = datetime(2026, 7, 31, 21, 0, tzinfo=UTC)
PROFILE = "us-current-index-research"
RUNNER: Any = SimpleNamespace(subject="this run")


def rolling(last: ActionAuditChainReceipt, day: int) -> ActionAuditChainReceipt:
    """The next audit of a chain, some of them of one hour."""
    return ActionAuditChainReceipt.create(
        listing_id=last.listing_id,
        provider=last.provider,
        audit_scope=ActionAuditScope.ROLLING,
        previous_receipt_hash=last.receipt_hash,
        full_anchor_receipt_hash=last.full_anchor_receipt_hash,
        history_start=date(2026, 6, 17),
        history_end=date(2026, 8, 3) + timedelta(days=day),
        covered_through_session=date(2026, 8, 3) + timedelta(days=day),
        window_action_hash=fixture_digest(f"window-{day}"),
        action_set_hash="a" * 64,
        raw_evidence_hash="1" * 64,
        mapping_revision="c" * 64,
        data_policy_hash="d" * 64,
        provider_receipt_hash="2" * 64,
        observed_at=NOW + timedelta(hours=day // 4),
    )


def a_history(before: DuckDbWorkspaceMaintenanceRegistry) -> list[ActionAuditChainReceipt]:
    """An update that ended, one that waits, one that still runs, a hundred audits, a repair that
    failed and a day that was published; the audits, in their order."""
    cycles = [
        before.admit(
            WorkspaceMaintenanceRequest.create(
                market_profile_id=PROFILE,
                target_market_session=date(2026, 7, 31),
                knowledge_cutoff_at=NOW + timedelta(hours=k),
                trigger=MaintenanceTrigger.STARTUP,
                membership_revision=fixture_digest("membership"),
                data_policy_hash=fixture_digest("data-policy"),
                feature_policy_hash=fixture_digest("feature-policy"),
            ),
            observed_at=NOW + timedelta(hours=k),
        ).cycle_id
        for k in range(3)
    ]
    for k, cycle in enumerate(cycles):
        for last in ("first", "second"):
            before.owned_by(f"task-{k}").record_working_manifest(
                cycle,
                manifest_revision=fixture_digest(f"{last}-{k}"),
                authority="candidate_preparation",
                observed_at=NOW + timedelta(hours=k),
            )
    before.update(
        cycles[0],
        phase=MaintenancePhase.COMPLETED,
        status=MaintenanceStatus.COMPLETED,
        observed_at=NOW + timedelta(minutes=5),
        change_set=MarketDataChangeSet(
            listing_changes=(), membership_additions=("listing-nvda",), receipt_hashes=()
        ),
        effect_receipts=(fixture_digest("effect"),),
    )
    before.update(
        cycles[1],
        phase=MaintenancePhase.MARKET_DATA,
        status=MaintenanceStatus.DEFERRED,
        observed_at=NOW + timedelta(hours=1, minutes=5),
        retry_after_at=NOW + timedelta(hours=2),
        failure_code="data.daily_bar_not_final",
        transport_workers=2,
    )
    audits = [full_action_audit_anchor(observed_at=NOW)]
    for day in range(99):
        audits.append(rolling(audits[-1], day))
    assert all(before.record_action_audits(audits))
    before.record_data_remediation_failure(
        DataRemediationFailureReceipt.seal(
            maintenance_id="workspace-cycle:one",
            case_token=None,
            evidence_hash=None,
            failure_code="feature_input.resolution_tampered",
            retryable=False,
            execution_attempt_count=0,
            prior_failure_codes=("VALUEERROR",),
            agent_execution_hashes=(),
            model_context_audit_hashes=(),
            observed_at=NOW,
        )
    )
    with held().unit() as connection:
        at = round(NOW.timestamp() * 1_000_000)
        hour: dict[str, object] = {"receipt_hash": "told", "published_us": at}
        tell(
            *(held(), connection, EVENTS, before.workspace_id),
            *("data_update.received", "plan", hour),
            occurred_us=at,
            text='{"plan_hash":"plan"}',
        )
    return audits


AS_IT_WAS = {
    "workspace_maintenance_cycle": (
        "SELECT cycle_id, request_hash, request_json, phase, status, change_set_json,"
        " effects_json, retry_us, failure_code, transport_workers, created_us, updated_us"
        " FROM maintenance_cycle WHERE workspace_id = ?"
    ),
    "workspace_maintenance_event": (
        "SELECT event_id, subject_id, row_number() OVER (PARTITION BY subject_id ORDER BY seq),"
        " CASE type WHEN 'maintenance.noted' THEN json_extract(attrs, '$.kind')"
        " WHEN 'maintenance.admitted' THEN 'workspace_maintenance.admitted'"
        " ELSE 'workspace_maintenance.' || json_extract(attrs, '$.status') END,"
        " CASE type WHEN 'maintenance.noted' THEN text ELSE '{}' END, occurred_us"
        " FROM event LEFT JOIN event_text USING (seq)"
        " WHERE workspace_id = ? AND subject_kind = 'maintenance'"
    ),
    "action_audit_chain_receipt": (
        "SELECT receipt_hash, listing_id, provider, audit_scope, previous_receipt_hash,"
        " full_anchor_receipt_hash, covered_session, text, observed_us"
        " FROM action_audit JOIN event_text ON seq = received_seq WHERE workspace_id = ?"
        " ORDER BY receipt_hash"  # a restored store has them in no order of time
    ),
    "data_remediation_failure_receipt": (
        "SELECT subject_id, json_extract(attrs, '$.maintenance_id'), NULL,"
        " json_extract(attrs, '$.failure_code'), text, occurred_us"
        " FROM event JOIN event_text USING (seq) WHERE workspace_id = ?"
        " AND type = 'remediation.failed'"
    ),
    "workspace_data_update_receipt": (
        "SELECT subject_id, json_extract(attrs, '$.receipt_hash'), text, occurred_us"
        " FROM event JOIN event_text USING (seq) WHERE workspace_id = ?"
        " AND type = 'data_update.received'"
    ),
}
"""What the log says of a workspace, as the five tables of an earlier release held it."""


@pytest.fixture
def before(tmp_path: Path) -> Iterator[DuckDbWorkspaceMaintenanceRegistry]:
    """The registry the older store is written from."""
    folder = tmp_path / "before"
    folder.mkdir()
    history.open_history("before", "before", folder)
    yield DuckDbWorkspaceMaintenanceRegistry(workspace_on_log(folder, "before", "before"))
    history.close_history()


def moving(tmp_path: Path, before: DuckDbWorkspaceMaintenanceRegistry) -> Switch:
    """The switch of the older store's updates into the workspace `after`, carried and proved."""
    folder = tmp_path / "after"
    folder.mkdir()
    workspace_on_log(folder, "after", "after")
    store = duckdb.connect()
    with held().reading() as log:
        keep_rows(
            store,
            LIST_UPDATES,
            {
                table: [tuple(row) for row in log.execute(asked, (before.workspace_id,))]
                for table, asked in AS_IT_WAS.items()
            },
        )
    port = history.store()
    assert port is not None
    at = Moving("after", folder / "moved", lambda: port, lambda: nullcontext(store))
    (family,) = families((move.moved_family(),), at)
    family.step(RUNNER)
    assert family.verify(RUNNER)
    return switch((move.moved_family(),), at, lambda _: None)


def events(log: sqlite3.Connection) -> int:
    return int(log.execute("SELECT count(*) FROM event").fetchone()[0])


def test_every_question_is_answered_as_before_and_the_chain_goes_on(
    tmp_path: Path, before: DuckDbWorkspaceMaintenanceRegistry
) -> None:
    """All but the update that still ran, which stands stopped; an audit the log has already keeps
    the hour it was first seen at there, and a second taking adds nothing."""
    audits = a_history(before)
    move_in = moving(tmp_path, before)
    after = DuckDbWorkspaceMaintenanceRegistry("after")
    seen_then = replace(audits[0], observed_at=NOW - timedelta(days=1))
    after.record_action_audit(seen_then)
    move_in.ready(RUNNER)
    move_in.take(RUNNER)

    ran = before.latest_cycle(PROFILE)
    assert ran is not None and ran.status is MaintenanceStatus.RUNNING
    binds = before.working_binds()
    for cycle in {bind.cycle_id for bind in binds}:
        stood = before.cycle(cycle)
        if cycle == ran.cycle_id:
            stood = replace(stood, status=MaintenanceStatus.BLOCKED, failure_code=WORKER_LOST)
        assert after.cycle(cycle) == stood
        assert after.working_manifest(cycle) == before.working_manifest(cycle)
    assert [replace(one, sequence=0) for one in after.working_binds()] == [
        replace(one, sequence=0) for one in binds
    ]
    asked = (("listing-aapl",), "fixture")
    assert after.action_audits(*asked, full_only=True) == (seen_then,)
    assert after.latest_action_audits(*asked) == before.latest_action_audits(*asked)
    assert after.latest_data_remediation_failure() == before.latest_data_remediation_failure()
    with held().reading() as log:
        published = "SELECT count(DISTINCT text), count(*) FROM event JOIN event_text USING (seq)"
        published += " WHERE type = 'data_update.received' AND subject_id = 'plan'"
        assert tuple(log.execute(published).fetchone()) == (1, 2)
        so_far = events(log)
    move_in.take(RUNNER)
    with held().reading() as log:
        assert events(log) == so_far

    again = replace(audits[-1], observed_at=NOW + timedelta(days=9))
    assert after.record_action_audits((again, rolling(audits[-1], 99))) == (False, True)
    held().flush()
    with held().reading() as log, closing(replay(log, tmp_path / "again.sqlite")) as made:
        assert differences(log, made) == []


ASKED = '{"market_profile_id": "us",  "target_market_session": "2026-07-31"}'
HOUR = 3_600_000_000


def update(name: str, status: str, began: int, *stood: Any) -> tuple[Any, ...]:
    changes, effects, retry, why = stood or (None, "[]", None, None)
    given = (name, f"r-{name}", ASKED, "quality", status, changes, effects, retry, why, 4)
    return (*given, began * HOUR, 9 * HOUR)


def audit(name: str, after: str | None, seen: int) -> tuple[Any, ...]:
    return name, "l", "p", "full", after, "a", "2026-07-31", "{}", seen * HOUR


def test_each_row_is_one_event_to_the_letter_and_in_its_order(tmp_path: Path) -> None:
    """An update that still ran is told as stopped; an audit comes after the one it names, seen in
    the same hour or, by a clock that went back, before it; a table a store lacks has no rows."""
    store = duckdb.connect()
    rows: dict[str, list[tuple[Any, ...]]] = {
        "workspace_maintenance_cycle": [
            update("done", "completed", 1, '{"a": 1.0}', '["e"]', None, None),
            update("ran", "running", 0),
            update("waits", "deferred", 2, None, "[]", HOUR, "data.not_final"),
        ],
        "workspace_maintenance_event": [
            ("1", "done", 2, "k", "{ }", HOUR),
            ("2", "done", 1, "k", '{"b":  2}', HOUR),
            ("3", "gone", 1, "k", "{}", HOUR),
        ],
        "action_audit_chain_receipt": [
            *[audit("c", "b", 1), audit("b", "a", 1), audit("a", None, 1)],
            *[audit("y", "x", 0), audit("x", None, 2), audit("lone", "lost", 3)],
        ],
    }
    keep_rows(store, LIST_UPDATES, rows)
    store.execute("DROP TABLE data_remediation_failure_receipt")
    at = Moving("w", tmp_path, lambda: pytest.fail("the lake"), lambda: nullcontext(store))
    family = move.moved_family()
    family.carry(at)
    ((was, now),) = family.proof(at)
    assert was == now and was[0] == 12
    laid = at.kept(family.name).to_pylist()
    assert [(one["type"].partition(".")[2], one["subject"]) for one in laid] == [
        *[("admitted", "ran"), ("moved", "ran")],
        *[("admitted", "done"), ("noted", "done"), ("noted", "done"), ("settled", "done")],
        *[("admitted", "waits"), ("moved", "waits"), ("noted", "gone")],
        *[("received", name) for name in ("a", "b", "c", "x", "y", "lone")],
    ]
    assert [one["text"] for one in laid[2:6]] == [
        *(ASKED, '{"b":  2}', "{ }"),
        '{"change_set":{"a": 1.0},"effect_receipts":["e"]}',
    ]
    ran, waits = (json.loads(laid[place]["attrs"]) for place in (1, 7))
    assert (ran["status"], ran["failure_code"], laid[1]["text"]) == ("blocked", WORKER_LOST, None)
    assert (waits["status"], waits["failure_code"]) == ("deferred", "data.not_final")
    assert (waits["retry_us"], waits["updated_us"], waits["transport_workers"]) == (
        *(HOUR, 9 * HOUR),
        4,
    )


AUDIT = full_action_audit_anchor(observed_at=NOW)


def older(seen: datetime, **other: str) -> Any:
    """An older store that saw the audit at this hour, its document otherwise as given."""
    store = duckdb.connect()
    text = json.dumps(asdict(replace(AUDIT, observed_at=seen)) | other, default=str)
    whose = (AUDIT.receipt_hash, AUDIT.listing_id, AUDIT.provider, AUDIT.audit_scope.value)
    chain = (None, AUDIT.full_anchor_receipt_hash, AUDIT.covered_through_session)
    row = (*whose, *chain, text, round(seen.timestamp() * 1_000_000))
    keep_rows(store, LIST_UPDATES, {"action_audit_chain_receipt": [row]})
    return store


@pytest.mark.parametrize("first", ["taken", "recorded"])
def test_an_audit_seen_at_two_hours_on_two_data_roots_is_one_audit(
    tmp_path: Path, first: str
) -> None:
    """Whether the first took it from its older store or saw it itself; restored on the second it
    adds nothing, and the hour the second has stands."""
    with into(tmp_path / "one", older(NOW)) as one:
        if first == "taken":
            taken(one, move.moved_family())
        else:
            assert DuckDbWorkspaceMaintenanceRegistry("w").record_action_audit(AUDIT)
            held().flush()
        restored = left_by(one.port().root, tmp_path / "restored")
    later = NOW + timedelta(days=1)
    with into(tmp_path / "two", older(later)) as two:
        so_far = taken(two, move.moved_family())
        carried_record.refuse_unfit(restored / carried_record.FOLDER, two.port().root)
        assert carried_record.admit(restored) == 0
        assert held().read(TOLD_SO_FAR, ())[0][0] == so_far
        (stands,) = DuckDbWorkspaceMaintenanceRegistry("w").action_audits(
            ("listing-aapl",), "fixture"
        )
        assert stands == replace(AUDIT, observed_at=later)


def test_another_document_under_an_audits_receipt_is_refused_in_a_restore(tmp_path: Path) -> None:
    """Only the hour may differ, whichever of the document's fields it is."""
    with into(tmp_path / "one", older(NOW, raw_evidence_hash="another")) as one:
        taken(one, move.moved_family())
        restored = left_by(one.port().root, tmp_path / "restored")
    with into(tmp_path / "two", older(NOW)) as two:
        so_far = taken(two, move.moved_family())
        with pytest.raises(DataError, match=f"holds action_audit.received {AUDIT.receipt_hash}"):
            carried_record.refuse_unfit(restored / carried_record.FOLDER, two.port().root)
        assert held().read(TOLD_SO_FAR, ())[0][0] == so_far
