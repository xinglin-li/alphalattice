"""The earlier releases' six tables of decisions on a list's inputs, brought to the log.

Each row is the event it was written by and, where it moved on, the event it ended by: a company set
aside and used again, on evidence or by a person's word, a question with its answer and how it
stands, a source put off and tried again, an admission, the list checked from, a grant given and
taken back. They come in the order of their hours. A row that kept no hour of an answer has the
hour of its question.

A company set aside names its list alone; the market of that list, by which a Panel leaves its days
out, is what the workspace's own store says or, once its lists stand in the lake, their registration
on the log.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, Final

import pyarrow as pa

from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.input_decisions import EVENTS
from alphalattice.foundation.data_layer.store_move import MovedFamily, Moving
from alphalattice.foundation.data_layer.told_move import (
    Step,
    Tables,
    Told,
    apart,
    old_rows,
    said,
)
from alphalattice.kernel.identity import blake3_digest

_COLUMNS: Final = {
    "listing_quarantine": (
        "quarantine_hash candidate_manifest_revision listing_id reason_codes_json evidence_hash"
        " agent_proposal_hash execution_receipt_hash recheck_after_at lifecycle created_at"
        " cleared_at qualification_receipt_hash effective_session cleared_effective_session"
        " continued_from_quarantine_hash continuation_json withdrawal_json"
    ),
    "feature_input_agent_case": (
        "case_token manifest_revision case_kind failure_code evidence_hash listing_ids_json"
        " option_catalog_hash rediagnosis_count lifecycle created_at case_json case_record_hash"
        " resolution_json resolution_hash"
    ),
    "feature_input_provider_deferred": (
        "deferred_retry_id manifest_revision provider failure_code affected_listing_ids_json"
        " retry_after_at observed_workers next_workers evidence_hash policy_hash lifecycle"
        " created_at resolved_at"
    ),
    "feature_input_admission": (
        "admission_hash candidate_manifest_revision research_manifest_id"
        " research_manifest_revision quality_policy_hash temporal_identity_hash"
        " market_as_of_session knowledge_cutoff_at admitted_listing_count"
        " quarantined_listing_count admission_json created_at"
    ),
    "feature_input_candidate_binding": (
        "market_profile_id candidate_manifest_id candidate_manifest_revision observed_at"
    ),
    "feature_input_delegation": (
        "grant_hash case_token preparation_task_id document_json document_hash revoked_at"
    ),
}
_GIVEN: Final = "coalesce(epoch_us((document_json->>'$.issued_at')::TIMESTAMPTZ), 0)"
"""When a grant was given; one whose document does not say is as old as can be."""
_TOLD: Final = f"""
WITH told AS (
  SELECT epoch_us(created_at) AS occurred_us, 0 AS step, 'listing.set_aside' AS type,
  quarantine_hash AS subject, json_object('manifest_revision', candidate_manifest_revision,
    'market_profile', market, 'listing_id', listing_id, 'reasons', json(reason_codes_json),
    'evidence_hash', evidence_hash, 'agent_proposal_hash', agent_proposal_hash,
    'execution_receipt_hash', execution_receipt_hash, 'recheck_us', epoch_us(recheck_after_at),
    'first_session', effective_session::VARCHAR,
    'continued_from', continued_from_quarantine_hash)::VARCHAR AS attrs,
  continuation_json AS text
  FROM listing_quarantine LEFT JOIN list_market ON revision = candidate_manifest_revision
  UNION ALL
  SELECT epoch_us(cleared_at), 1, 'listing.taken_back', quarantine_hash,
  json_object('cleared_session', cleared_effective_session::VARCHAR,
    'qualification_receipt_hash', qualification_receipt_hash)::VARCHAR, NULL
  FROM listing_quarantine WHERE cleared_at IS NOT NULL AND lifecycle <> 'WITHDRAWN'
  UNION ALL
  SELECT epoch_us(cleared_at), 1, 'listing.withdrawn', quarantine_hash,
  json_object('cleared_session', cleared_effective_session::VARCHAR,
    'withdrawal_id', withdrawal_json->>'$.withdrawal_id')::VARCHAR, NULL
  FROM listing_quarantine WHERE lifecycle = 'WITHDRAWN'
  UNION ALL
  SELECT epoch_us(created_at), 0, 'input_question.asked', case_token,
  json_object('manifest_revision', manifest_revision, 'case_kind', case_kind,
    'failure_code', failure_code, 'evidence_hash', evidence_hash,
    'option_catalog_hash', option_catalog_hash, 'rediagnosis_count', rediagnosis_count,
    'case_hash', if(case_json IS NULL, NULL, case_record_hash))::VARCHAR,
  coalesce(case_json, json_object('listing_ids', json(listing_ids_json))::VARCHAR)
  FROM feature_input_agent_case
  UNION ALL
  SELECT epoch_us(created_at), 1, 'input_question.decided', case_token,
  json_object('status', if(lifecycle = 'RESOLVED', 'resolved', 'open'),
    'resolution_hash', resolution_hash)::VARCHAR, resolution_json
  FROM feature_input_agent_case WHERE resolution_json IS NOT NULL
  UNION ALL
  SELECT epoch_us(created_at), 2, 'input_question.moved', case_token,
  json_object('status', lower(lifecycle))::VARCHAR, NULL FROM feature_input_agent_case
  WHERE lifecycle <> 'OPEN' AND (lifecycle <> 'RESOLVED' OR resolution_json IS NULL)
  UNION ALL
  SELECT epoch_us(created_at), 0, 'input_source.put_off', deferred_retry_id,
  json_object('manifest_revision', manifest_revision, 'provider', provider,
    'failure_code', failure_code, 'retry_us', epoch_us(retry_after_at),
    'observed_workers', observed_workers, 'next_workers', next_workers,
    'evidence_hash', evidence_hash, 'policy_hash', policy_hash)::VARCHAR,
  affected_listing_ids_json FROM feature_input_provider_deferred
  UNION ALL
  SELECT epoch_us(resolved_at), 1, 'input_source.tried_again', deferred_retry_id,
  json_object('why', if(lifecycle = 'RESOLVED', 'answered', 'put_off_anew'))::VARCHAR, NULL
  FROM feature_input_provider_deferred WHERE resolved_at IS NOT NULL
  UNION ALL
  SELECT epoch_us(created_at), 0, 'input.admitted', admission_hash,
  json_object('candidate_revision', candidate_manifest_revision,
    'manifest_id', research_manifest_id, 'manifest_revision', research_manifest_revision,
    'quality_policy_hash', quality_policy_hash, 'temporal_identity_hash', temporal_identity_hash,
    'market_session', market_as_of_session::VARCHAR, 'knowledge_us', epoch_us(knowledge_cutoff_at),
    'admitted', admitted_listing_count, 'set_aside', quarantined_listing_count)::VARCHAR,
  admission_json FROM feature_input_admission
  UNION ALL
  SELECT epoch_us(observed_at), 0, 'input_candidate.bound', market_profile_id,
  json_object('manifest_id', candidate_manifest_id,
    'manifest_revision', candidate_manifest_revision)::VARCHAR, NULL
  FROM feature_input_candidate_binding
  UNION ALL
  SELECT {_GIVEN}, 0, 'input_grant.given', grant_hash,
  json_object('question', case_token, 'task_id', preparation_task_id,
    'document_hash', document_hash, 'workspace_digest', folder)::VARCHAR, document
  FROM feature_input_delegation JOIN grant_document USING (grant_hash)
  UNION ALL
  SELECT epoch_us(revoked_at), 1, 'input_grant.taken_back', grant_hash, '{{}}', NULL
  FROM feature_input_delegation WHERE revoked_at IS NOT NULL
)
SELECT type, subject, occurred_us, attrs, text FROM told ORDER BY occurred_us, step, type, subject
"""
"""The rows as events by their hours; of one hour, what began before what it ended by."""


_WAS: Final = " UNION ALL ".join(
    (
        said(
            "aside",
            "listing_quarantine LEFT JOIN list_market ON revision = candidate_manifest_revision",
            *("quarantine_hash", "candidate_manifest_revision", "market", "listing_id"),
            *("json(reason_codes_json)", "evidence_hash", "agent_proposal_hash"),
            *("execution_receipt_hash", "epoch_us(recheck_after_at)", "epoch_us(created_at)"),
            *("effective_session", "continued_from_quarantine_hash", "continuation_json"),
            *("lifecycle", "epoch_us(cleared_at)", "cleared_effective_session"),
            *("qualification_receipt_hash", "withdrawal_json->>'$.withdrawal_id'"),
        ),
        said(
            "questions",
            "feature_input_agent_case",
            *("case_token", "manifest_revision", "case_kind", "failure_code"),
            *("epoch_us(created_at)", "case_json", "if(case_json IS NULL, NULL, case_record_hash)"),
            *("resolution_json", "resolution_hash", "lower(lifecycle)"),
        ),
        said(
            "sources",
            "feature_input_provider_deferred",
            *("deferred_retry_id", "manifest_revision", "provider", "failure_code"),
            *("affected_listing_ids_json", "epoch_us(retry_after_at)", "epoch_us(created_at)"),
            *("lifecycle", "epoch_us(resolved_at)"),
        ),
        said(
            "admissions",
            "feature_input_admission",
            *("admission_hash", "candidate_manifest_revision", "research_manifest_id"),
            *("research_manifest_revision", "market_as_of_session", "admitted_listing_count"),
            *("quarantined_listing_count", "admission_json", "epoch_us(created_at)"),
        ),
        said(
            "candidates",
            "feature_input_candidate_binding",
            *("market_profile_id", "candidate_manifest_id", "candidate_manifest_revision"),
            "epoch_us(observed_at)",
        ),
        said(
            "grants",
            "feature_input_delegation JOIN grant_document USING (grant_hash)",
            *("grant_hash", "case_token", "preparation_task_id", "document", "document_hash"),
            *("folder", _GIVEN, "epoch_us(revoked_at)"),
        ),
    )
)
"""What each old row says."""
_ENDS: Final = "laid a LEFT JOIN laid e ON e.subject = a.subject AND e.type IN ({})"
_NOW: Final = " UNION ALL ".join(
    (
        said(
            "aside",
            _ENDS.format("'listing.taken_back', 'listing.withdrawn'")
            + " WHERE a.type = 'listing.set_aside'",
            *("a.subject", "a.attrs->>'$.manifest_revision'", "a.attrs->>'$.market_profile'"),
            *("a.attrs->>'$.listing_id'", "json(a.attrs->'$.reasons')"),
            *("a.attrs->>'$.evidence_hash'", "a.attrs->>'$.agent_proposal_hash'"),
            *("a.attrs->>'$.execution_receipt_hash'", "a.attrs->>'$.recheck_us'"),
            *("a.occurred_us", "a.attrs->>'$.first_session'", "a.attrs->>'$.continued_from'"),
            "a.text",
            "CASE e.type WHEN 'listing.taken_back' THEN 'CLEARED'"
            " WHEN 'listing.withdrawn' THEN 'WITHDRAWN' ELSE 'ACTIVE' END",
            *("e.occurred_us", "e.attrs->>'$.cleared_session'"),
            *("e.attrs->>'$.qualification_receipt_hash'", "e.attrs->>'$.withdrawal_id'"),
        ),
        said(
            "questions",
            _ENDS.format("'input_question.decided'")
            + " LEFT JOIN laid m ON m.subject = a.subject AND m.type = 'input_question.moved'"
            " AND m.place > coalesce(e.place, a.place) WHERE a.type = 'input_question.asked'",
            *("a.subject", "a.attrs->>'$.manifest_revision'", "a.attrs->>'$.case_kind'"),
            *("a.attrs->>'$.failure_code'", "a.occurred_us"),
            *("if(a.attrs->>'$.case_hash' IS NULL, NULL, a.text)", "a.attrs->>'$.case_hash'"),
            *("e.text", "e.attrs->>'$.resolution_hash'"),
            "coalesce(m.attrs->>'$.status', e.attrs->>'$.status', 'open')",
        ),
        said(
            "sources",
            _ENDS.format("'input_source.tried_again'") + " WHERE a.type = 'input_source.put_off'",
            *("a.subject", "a.attrs->>'$.manifest_revision'", "a.attrs->>'$.provider'"),
            *("a.attrs->>'$.failure_code'", "a.text", "a.attrs->>'$.retry_us'", "a.occurred_us"),
            "CASE e.attrs->>'$.why' WHEN 'answered' THEN 'RESOLVED'"
            " WHEN 'put_off_anew' THEN 'SUPERSEDED' ELSE 'ACTIVE' END",
            "e.occurred_us",
        ),
        said(
            "admissions",
            "laid WHERE type = 'input.admitted'",
            *("subject", "attrs->>'$.candidate_revision'", "attrs->>'$.manifest_id'"),
            *("attrs->>'$.manifest_revision'", "attrs->>'$.market_session'"),
            *("attrs->>'$.admitted'", "attrs->>'$.set_aside'", "text", "occurred_us"),
        ),
        said(
            "candidates",
            "laid WHERE type = 'input_candidate.bound'",
            *("subject", "attrs->>'$.manifest_id'", "attrs->>'$.manifest_revision'"),
            "occurred_us",
        ),
        said(
            "grants",
            _ENDS.format("'input_grant.taken_back'") + " WHERE a.type = 'input_grant.given'",
            *("a.subject", "a.attrs->>'$.question'", "a.attrs->>'$.task_id'", "a.text"),
            *("a.attrs->>'$.document_hash'", "a.attrs->>'$.workspace_digest'", "a.occurred_us"),
            "e.occurred_us",
        ),
    )
)
"""What the events laid down say of the same."""


def markets(moving: Moving) -> dict[str, str]:
    """The market of each list the workspace ever held, by the list's revision: as the log has it
    registered under the workspace, and as the workspace's own store says of one it has still."""
    found = moving.port().log.read(
        "SELECT json_extract(v.spec, '$.revision_sha256'), substr(l.name, length(?1) + 2)"
        " FROM definition_lineage l JOIN definition_version v USING (definition_id)"
        " WHERE l.family = 'universe' AND instr(l.name, ?1 || '/') = 1"
        " AND json_extract(v.spec, '$.revision_sha256') IS NOT NULL",
        (moving.workspace_id,),
    )
    lists = {"universe_manifest": "revision_sha256 market_profile_id"}
    (own,) = apart(old_rows(moving.source, lists), lists).values()
    here = zip(*(column.to_numpy(zero_copy_only=False) for column in own.columns), strict=True)
    return {str(revision): str(market) for revision, market in [*found, *here]}


def _beside(moving: Moving, tables: Tables) -> Tables:
    """Each list's market, and each grant's document without the folder it names."""
    lists = markets(moving)
    given = tables["feature_input_delegation"]
    names = given["grant_hash"].to_numpy(zero_copy_only=False)
    documents = [json.loads(one) for one in given["document_json"].to_numpy(zero_copy_only=False)]
    folders = [blake3_digest(str(one.pop("workspace", None)).encode()) for one in documents]
    kept = [canonical(one).decode() for one in documents]
    text = pa.string()
    return {
        "list_market": pa.table(
            {"revision": pa.array(list(lists), text), "market": pa.array(lists.values(), text)}
        ),
        "grant_document": pa.table(
            {
                "grant_hash": pa.array(names, text),
                "document": pa.array(kept, text),
                "folder": pa.array(folders, text),
            }
        ),
    }


_ANSWERED: Final = "input_question.decided"


def _given(step: Step) -> list[dict[str, Any]]:
    """The receipts a step answers its question by, each with what came of it: the one that stands
    first, then those given before it."""
    said = json.loads(step.text or "{}") if step.type == _ANSWERED else {}
    each = [said, *said.get("prior_decisions", ())]
    return [
        {part: one[part] for part in ("receipt", "effect") if part in one}
        for one in each
        if "receipt" in one
    ]


def _stood(step: Step, held: Sequence[Step]) -> bool:
    """A question that still waited, one whose answer was not carried out, and the list checked
    from: a store keeps the newest of each alone. An answer is a person's or a rule's own word, so
    it only stood where the log has each of its receipts, with what came of it."""
    if step.type == _ANSWERED:
        known = [one for other in held for one in _given(other)]
        return step.attrs["status"] == "open" and all(
            any(one.items() <= other.items() for other in known) for one in _given(step)
        )
    if step.type == "input_question.moved":
        return bool(step.attrs["status"] == "waiting")
    return step.type == "input_candidate.bound"


def _named(step: Step) -> str:
    """The receipt an answer stands by."""
    receipts = [one["receipt"].get("receipt_hash") for one in _given(step)[:1]]
    return "".join(f" by receipt {one}" for one in receipts if one)


DECISIONS: Final = Told(
    *("list-decisions", _COLUMNS, EVENTS, _TOLD, _WAS, _NOW),
    beside=_beside,
    stood=_stood,
    named=_named,
)


def moved_family() -> MovedFamily:
    """The family these six tables move in, together."""
    return DECISIONS.family()


__all__ = ["DECISIONS", "markets", "moved_family"]
