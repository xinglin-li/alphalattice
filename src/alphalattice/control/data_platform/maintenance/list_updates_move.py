"""The earlier releases' five tables of a list's updates, brought to the log as its events.

Each row is one event with its text as it stood: an update's request, its notes in the order they
came, a company's audit after the one it names, a published update, a repair that failed. Where an
update stood is one more event, after its notes. One that still ran is told as stopped, since
nothing of the release that ran it goes on; the next update begins anew.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alphalattice.foundation.data_layer.list_updates import AUDIT, audit_says
from alphalattice.foundation.data_layer.store_move import MovedFamily
from alphalattice.foundation.data_layer.told_move import Step, Told, said

from .contracts import MaintenanceStatus
from .registry import EVENTS, FINISHED, WORKER_LOST

_COLUMNS: Final = {
    "workspace_maintenance_cycle": (
        "cycle_id request_hash request_json phase status change_set_json effect_receipts_json"
        " retry_after_at failure_code transport_workers created_at updated_at"
    ),
    "workspace_maintenance_event": "cycle_id sequence kind details_json recorded_at",
    "action_audit_chain_receipt": (
        "receipt_hash listing_id provider audit_scope previous_receipt_hash"
        " full_anchor_receipt_hash covered_through_session receipt_json observed_at"
    ),
    "data_remediation_failure_receipt": (
        "receipt_hash maintenance_id failure_code receipt_json observed_at"
    ),
    "workspace_data_update_receipt": "plan_hash receipt_hash receipt_json published_at",
}
_ENDED: Final = ", ".join(f"'{status.value}'" for status in sorted(FINISHED))
_STOPPED: Final = (
    f"if(status = '{MaintenanceStatus.RUNNING.value}', '{MaintenanceStatus.BLOCKED.value}', status)"
)
_WHY: Final = f"if(status = '{MaintenanceStatus.RUNNING.value}', '{WORKER_LOST}', failure_code)"
_TOLD: Final = f"""
WITH RECURSIVE chain AS (
  SELECT receipt_hash, observed_at AS hour, 0 AS depth FROM action_audit_chain_receipt
  WHERE previous_receipt_hash IS NULL
  OR previous_receipt_hash NOT IN (SELECT receipt_hash FROM action_audit_chain_receipt)
  UNION ALL
  SELECT r.receipt_hash, greatest(r.observed_at, c.hour), c.depth + 1
  FROM action_audit_chain_receipt r JOIN chain c ON r.previous_receipt_hash = c.receipt_hash
), told AS (
  SELECT 0 AS part, created_at AS began, cycle_id AS whose, 0 AS step,
  'maintenance.admitted' AS type, cycle_id AS subject, epoch_us(created_at) AS occurred_us,
  json_object('request_hash', request_hash,
    'market_profile', request_json->>'$.market_profile_id',
    'target_session', request_json->>'$.target_market_session')::VARCHAR AS attrs,
  request_json AS text FROM workspace_maintenance_cycle
  UNION ALL
  SELECT 0, coalesce(c.created_at, 'infinity'), e.cycle_id, sequence, 'maintenance.noted',
  e.cycle_id, epoch_us(recorded_at), json_object('kind', kind)::VARCHAR, details_json
  FROM workspace_maintenance_event e LEFT JOIN workspace_maintenance_cycle c USING (cycle_id)
  UNION ALL
  SELECT 0, created_at, cycle_id, {2**62},
  if(status IN ({_ENDED}), 'maintenance.settled', 'maintenance.moved'), cycle_id,
  epoch_us(updated_at), json_object('phase', phase, 'status', {_STOPPED},
    'retry_us', epoch_us(retry_after_at), 'failure_code', {_WHY},
    'transport_workers', transport_workers, 'updated_us', epoch_us(updated_at))::VARCHAR,
  '{{' || nullif(concat_ws(',', '"change_set":' || change_set_json,
    if(effect_receipts_json = '[]', NULL, '"effect_receipts":' || effect_receipts_json)), '')
  || '}}' FROM workspace_maintenance_cycle
  UNION ALL
  SELECT 1, hour, '', depth, 'action_audit.received', receipt_hash, epoch_us(observed_at),
  json_object('listing_id', listing_id, 'provider', provider, 'audit_scope', audit_scope,
    'previous_receipt_hash', previous_receipt_hash,
    'full_anchor_receipt_hash', full_anchor_receipt_hash,
    'covered_session', covered_through_session::VARCHAR)::VARCHAR,
  receipt_json FROM action_audit_chain_receipt JOIN chain USING (receipt_hash)
  UNION ALL
  SELECT 2, observed_at, '', 0, 'remediation.failed', receipt_hash, epoch_us(observed_at),
  json_object('maintenance_id', maintenance_id, 'failure_code', failure_code)::VARCHAR,
  receipt_json FROM data_remediation_failure_receipt
  UNION ALL
  SELECT 3, published_at, '', 0, 'data_update.received', plan_hash, epoch_us(published_at),
  json_object('receipt_hash', receipt_hash, 'published_us', epoch_us(published_at))::VARCHAR,
  receipt_json FROM workspace_data_update_receipt
)
SELECT type, subject, occurred_us, attrs, text FROM told ORDER BY part, began, whose, step, subject
"""
"""The rows as events, in the order the log is to have them: an update with its notes and where it
stood, then the audits by their hour, each after the one it names. One that names an audit the store
lacks stands by its own hour: whether the log has that audit is asked as it is told."""


_WAS: Final = " UNION ALL ".join(
    (
        said(
            "updates",
            "workspace_maintenance_cycle",
            *("cycle_id", "request_hash", "request_json", "epoch_us(created_at)", "phase"),
            *(_STOPPED, _WHY, "transport_workers", "epoch_us(retry_after_at)"),
            *("epoch_us(updated_at)", "json(change_set_json)", "json(effect_receipts_json)"),
        ),
        said(
            "notes",
            "workspace_maintenance_event",
            *("cycle_id", "row_number() OVER (PARTITION BY cycle_id ORDER BY sequence)"),
            *("kind", "details_json", "epoch_us(recorded_at)"),
        ),
        said(
            "audits",
            "action_audit_chain_receipt",
            *("receipt_hash", "listing_id", "provider", "audit_scope", "previous_receipt_hash"),
            *("full_anchor_receipt_hash", "covered_through_session", "receipt_json"),
            *("epoch_us(observed_at)", "true"),
        ),
        said(
            "failures",
            "data_remediation_failure_receipt",
            *("receipt_hash", "maintenance_id", "failure_code", "receipt_json"),
            "epoch_us(observed_at)",
        ),
        said(
            "published",
            "workspace_data_update_receipt",
            *("plan_hash", "receipt_hash", "receipt_json"),
            *("epoch_us(published_at)", "epoch_us(published_at)"),
        ),
    )
)
"""What each old row says."""
_IS: Final = " UNION ALL ".join(
    (
        said(
            "updates",
            "laid a JOIN laid s ON s.subject = a.subject AND s.place > a.place"
            " AND s.type IN ('maintenance.moved', 'maintenance.settled')"
            " WHERE a.type = 'maintenance.admitted'",
            *("a.subject", "a.attrs->>'$.request_hash'", "a.text", "a.occurred_us"),
            *(f"s.attrs->>'$.{name}'" for name in ("phase", "status", "failure_code")),
            *(f"s.attrs->>'$.{name}'" for name in ("transport_workers", "retry_us", "updated_us")),
            *("s.text->'$.change_set'", "coalesce(s.text->'$.effect_receipts', '[]')"),
        ),
        said(
            "notes",
            "laid WHERE type = 'maintenance.noted'",
            *("subject", "row_number() OVER (PARTITION BY subject ORDER BY place)"),
            *("attrs->>'$.kind'", "text", "occurred_us"),
        ),
        said(
            "audits",
            "laid r LEFT JOIN laid p ON p.type = r.type"
            " AND p.subject = r.attrs->>'$.previous_receipt_hash'"
            " WHERE r.type = 'action_audit.received'",
            *("r.subject", "r.attrs->>'$.listing_id'", "r.attrs->>'$.provider'"),
            *("r.attrs->>'$.audit_scope'", "r.attrs->>'$.previous_receipt_hash'"),
            *("r.attrs->>'$.full_anchor_receipt_hash'", "r.attrs->>'$.covered_session'"),
            *("r.text", "r.occurred_us", "coalesce(p.place < r.place, true)"),
        ),
        said(
            "failures",
            "laid WHERE type = 'remediation.failed'",
            *("subject", "attrs->>'$.maintenance_id'", "attrs->>'$.failure_code'"),
            *("text", "occurred_us"),
        ),
        said(
            "published",
            "laid WHERE type = 'data_update.received'",
            *("subject", "attrs->>'$.receipt_hash'", "text"),
            *("occurred_us", "attrs->>'$.published_us'"),
        ),
    )
)
"""What the events laid down say of the same."""


def _says(step: Step) -> Step:
    """An audit is the same whenever it was seen: the hour the log has stands."""
    if step.type != AUDIT:
        return step
    return step._replace(occurred_us=0, attrs=audit_says(step.attrs, step.text), text=None)


def _stood(step: Step, _held: Sequence[Step]) -> bool:
    """Where an update stood that had not ended."""
    return bool(step.type == "maintenance.moved")


def _follows(step: Step) -> str | None:
    """The audit an audit goes on from."""
    before: str | None = step.attrs.get("previous_receipt_hash")
    return before if step.type == AUDIT else None


UPDATES: Final = Told(
    *("list-updates", _COLUMNS, EVENTS, _TOLD, _WAS, _IS),
    says=_says,
    stood=_stood,
    follows=_follows,
)


def moved_family() -> MovedFamily:
    """The family these five tables move in, together."""
    return UPDATES.family()


__all__ = ["UPDATES", "moved_family"]
