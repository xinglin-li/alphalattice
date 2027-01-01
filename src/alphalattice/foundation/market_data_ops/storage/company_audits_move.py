"""The earlier releases' three tables of a source's answers, their checks and the remedies carried
out, brought to the log.

An audit was kept once more, whole, for each list that took it on. The one it was made as is named
by the series revision that audit wrote: it is told whole, and the others as names of it. Where a
store names none, each is told whole. No row says when a list took an audit on, so that is told at
the audit's own hour.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Final

import pyarrow as pa

from alphalattice.foundation.data_layer import told_move
from alphalattice.foundation.data_layer.store_move import MovedFamily, Moving
from alphalattice.foundation.data_layer.told_move import said
from alphalattice.foundation.market_data_ops.storage.company_audits import EVENTS, RECEIPT

_SHARED: Final = ("provider", "manifest_revision", "requested_as_of", "observed_at")
_NUMBERS: Final = {
    "max_adjusted_close_difference_bps": "DOUBLE",
    "adjusted_close_mismatch_count": "BIGINT",
}
_COLUMNS: Final = {
    "action_audit_receipt": " ".join((*RECEIPT, *_SHARED)),
    "provider_attempt": (
        "attempt_id listing_id failure_code range_start range_end outcome observed_at"
    ),
    "remediation_execution": "proposal_hash option_id executed_at",
}
_FOUND: Final = ", ".join((*RECEIPT[1:], "provider", "requested_as_of", "observed_at", "asked"))
"""What an audit found, whatever list it was made for."""


def _said_as(name: str) -> str:
    """A receipt's value as an event's text has it."""
    return f"{name}::{_NUMBERS[name]}" if name in _NUMBERS else f"{name}::VARCHAR"


_RECEIPT: Final = f"json_array({', '.join(map(_said_as, RECEIPT))})"
_AUDITS: Final = f"""
audit AS (
  SELECT *, receipt_hash IN (SELECT source_receipt_hash FROM audit_made) AS made,
  receipt_hash IN (SELECT receipt_hash FROM audit_asked) AS asked FROM action_audit_receipt
), known AS (
  SELECT *, min(receipt_hash) FILTER (made) OVER (PARTITION BY {_FOUND}) AS original FROM audit
)"""
_TOLD: Final = f"""
WITH {_AUDITS}, told AS (
  SELECT 0 AS step, 'company_audit.sealed' AS type, manifest_revision AS subject,
  epoch_us(observed_at) AS occurred_us, json_object('provider', provider, 'manifest_revision',
    manifest_revision, 'requested_as_of', requested_as_of::VARCHAR, 'companies', count(*),
    'asked', CASE WHEN asked THEN true END)::VARCHAR AS attrs,
  to_json(list({_RECEIPT} ORDER BY receipt_hash))::VARCHAR AS text
  FROM known WHERE made OR original IS NULL
  GROUP BY provider, manifest_revision, requested_as_of, observed_at, asked
  UNION ALL
  SELECT 1, 'company_audit.bound', manifest_revision, epoch_us(observed_at),
  json_object('manifest_revision', manifest_revision, 'companies', count(*))::VARCHAR,
  to_json(list(json_array(receipt_hash, original) ORDER BY receipt_hash))::VARCHAR
  FROM known WHERE NOT made AND original IS NOT NULL GROUP BY manifest_revision, observed_at
  UNION ALL
  SELECT 2, 'company_fetch.answered', outcome, epoch_us(observed_at),
  json_object('companies', count(*))::VARCHAR,
  to_json(list(json_array(listing_id, range_start, range_end, failure_code, attempt_id)
    ORDER BY listing_id, attempt_id))::VARCHAR
  FROM provider_attempt GROUP BY outcome, observed_at
  UNION ALL
  SELECT 3, 'remedy.executed', proposal_hash, epoch_us(executed_at),
  json_object('option_id', option_id)::VARCHAR, NULL FROM remediation_execution
)
SELECT type, subject, occurred_us, attrs, text FROM told
ORDER BY occurred_us, step, subject, attrs
"""
"""The rows as events: what was found before the lists that took it on, by the hour."""
_WAS: Final = " UNION ALL ".join(
    (
        said(
            "audits",
            "action_audit_receipt",
            *(_said_as(name) for name in RECEIPT),
            *("provider", "manifest_revision", "requested_as_of", "epoch_us(observed_at)"),
            "receipt_hash IN (SELECT receipt_hash FROM audit_asked)",
        ),
        said(
            "answers",
            "provider_attempt",
            *("attempt_id", "listing_id", "failure_code", "range_start", "range_end", "outcome"),
            "epoch_us(observed_at)",
        ),
        said(
            "remedies",
            "remediation_execution",
            "proposal_hash",
            "option_id",
            "epoch_us(executed_at)",
        ),
    )
)
"""What each old row says."""


def _text_says(at: int, name: str) -> str:
    """A receipt's value read from an event's text, as `_said_as` has it."""
    said_so = f"one.value->>{at}"
    return f"({said_so})::{_NUMBERS[name]}" if name in _NUMBERS else said_so


_SEALED: Final = (
    "(SELECT "
    + ", ".join(f"{_text_says(at, name)} AS {name}" for at, name in enumerate(RECEIPT))
    + ", e.attrs->>'$.provider' AS provider, e.subject AS manifest_revision,"
    " e.attrs->>'$.requested_as_of' AS requested_as_of, e.occurred_us,"
    " coalesce((e.attrs->>'$.asked')::BOOLEAN, false) AS asked"
    " FROM laid e, json_each(e.text) one WHERE e.type = 'company_audit.sealed')"
)
_NOW: Final = " UNION ALL ".join(
    (
        said(
            "audits",
            _SEALED,
            *RECEIPT,
            *("provider", "manifest_revision", "requested_as_of", "occurred_us", "asked"),
        ),
        said(
            "audits",
            f"laid b, json_each(b.text) p JOIN {_SEALED} s ON s.receipt_hash = p.value->>1"
            " WHERE b.type = 'company_audit.bound'",
            *("p.value->>0", *(f"s.{name}" for name in RECEIPT[1:]), "s.provider", "b.subject"),
            *("s.requested_as_of", "b.occurred_us", "s.asked"),
        ),
        said(
            "answers",
            "laid e, json_each(e.text) one WHERE e.type = 'company_fetch.answered'",
            *("one.value->>4", "one.value->>0", "one.value->>3", "one.value->>1"),
            *("one.value->>2", "e.subject", "e.occurred_us"),
        ),
        said(
            "remedies",
            "laid WHERE type = 'remedy.executed'",
            *("subject", "attrs->>'$.option_id'", "occurred_us"),
        ),
    )
)
"""What the events laid down say of the same."""


def _beside(moving: Moving, _tables: told_move.Tables) -> told_move.Tables:
    """The audits the series revisions name as the ones they come from, and those of the store of
    the companies asked about."""
    made = {"provider_adjusted_series_revision": "source_receipt_hash"}
    asked = {"action_audit_receipt": "receipt_hash"}
    if moving.asked is None:
        none = told_move.old_rows(moving.source, asked).slice(0, 0)
        return {"audit_made": told_move.old_rows(moving.source, made), "audit_asked": none}
    stores = (moving.source, moving.asked)
    return {
        "audit_made": pa.concat_tables([told_move.old_rows(store, made) for store in stores]),
        "audit_asked": told_move.old_rows(moving.asked, asked),
    }


def _stood(step: told_move.Step, held: Sequence[told_move.Step]) -> bool:
    """A store kept in the middle of an operation has a part of what one hour's event says."""
    if step.text is None:
        return False
    rows = _rows(step)
    said_of = {**step.attrs, "companies": None}
    return any(
        other is not step
        and (other.type, other.occurred_us) == (step.type, step.occurred_us)
        and {**other.attrs, "companies": None} == said_of
        and rows <= _rows(other)
        for other in held
    )


def _rows(step: told_move.Step) -> set[str]:
    return {json.dumps(row) for row in json.loads(step.text or "[]")}


AUDITS: Final = told_move.Told(
    *("company-audits", _COLUMNS, EVENTS, _TOLD, _WAS, _NOW), beside=_beside, stood=_stood
)


def moved_family() -> MovedFamily:
    """The family these three tables move in, together."""
    return AUDITS.family()


__all__ = ["AUDITS", "moved_family"]
