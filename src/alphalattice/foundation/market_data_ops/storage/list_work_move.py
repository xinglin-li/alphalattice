"""The earlier releases' tables of the operations on a list, brought to the log.

Each operation is one event that takes it over with its companies as they stood, and each wait a
source asked it for is told after it. One that had not ended, or whose prices no publication had
taken yet, is told as stopped: its companies are to be fetched again, but for those a list being
taken in had fetched and not audited, whose rows go to the operation's folder (`OperationFiles`)
and are audited from there. What a stopped upkeep had
changed in a company's prices is told as a change nothing says was written, which holds whether
those prices are still there or not.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import fields
from typing import Any, Final

import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.control.workspace_runtime.database import table_columns
from alphalattice.foundation.data_layer import store_move, told_move
from alphalattice.foundation.data_layer.operation_files import Laid, OperationFiles, standing
from alphalattice.foundation.data_layer.store_move import MovedFamily, Moving
from alphalattice.foundation.data_layer.told_move import said
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.sources.sanitization import RAW_BAR_SCHEMA

from .list_work import EVENTS, TAKEN_OVER, ListWork

_WAITING: Final = {"market_delta": "observed_at"}
_FETCHED: Final = {
    "prices": ("onboarding_raw_stage", (*RAW_BAR_SCHEMA.names, "ingestion_id", "observed_at")),
    "actions": ("onboarding_action_stage", tuple(one.name for one in fields(CorporateActionEvent))),
}
"""The tables of what a list being taken in had fetched, by the names an operation's files have for
their rows, each with its columns there."""
_COLUMNS: Final = {
    "current_universe_onboarding": (
        "onboarding_id candidate_manifest_hash candidate_manifest_json acquisition_manifest_id"
        " acquisition_manifest_revision history_start as_of_session lifecycle"
        " quality_admission_hash research_manifest_id research_manifest_revision created_at"
        " updated_at"
    ),
    "current_universe_onboarding_listing": (
        "onboarding_id listing_id symbol calendar_id state failure_code raw_through updated_at"
    ),
    "current_universe_hydration_deferred": (
        "deferred_retry_id onboarding_id failure_code retry_after_at observed_workers"
        " next_workers affected_listing_set_hash transport_policy_hash created_at resolved_at"
    ),
    "current_universe_maintenance": (
        "maintenance_id research_manifest_id research_manifest_revision as_of_session lifecycle"
        " created_at updated_at"
    ),
    "current_universe_maintenance_listing": (
        "maintenance_id listing_id symbol state failure_code raw_through change_json"
        " attempt_count retry_grant_receipt_hash retry_grant_wait_until retry_grant_consumed_at"
        " updated_at"
    ),
}
_WORK: Final = """
work AS (
  SELECT *, lifecycle <> 'COMPLETED' OR updated_at >= (SELECT min(observed_at) FROM market_delta)
    IS TRUE AS stopped FROM (
    SELECT 'taking_in' AS kind, onboarding_id AS work_id, candidate_manifest_hash AS candidate_hash,
    candidate_manifest_json AS candidate, acquisition_manifest_id AS manifest_id,
    acquisition_manifest_revision AS manifest_revision, history_start, as_of_session, lifecycle,
    quality_admission_hash AS quality_hash, research_manifest_id AS taken_id,
    research_manifest_revision AS taken_revision, created_at, updated_at
    FROM current_universe_onboarding
    UNION ALL BY NAME
    SELECT 'upkeep' AS kind, maintenance_id AS work_id, research_manifest_id AS manifest_id,
    research_manifest_revision AS manifest_revision, as_of_session, lifecycle, created_at,
    updated_at FROM current_universe_maintenance)
), unit AS (
  SELECT u.* REPLACE (
    CASE WHEN w.stopped THEN if(f.listing_id IS NULL, 'PENDING', 'RAW_READY') ELSE u.state END
      AS state,
    CASE WHEN NOT w.stopped THEN u.failure_code END AS failure_code,
    CASE WHEN NOT w.stopped OR u.change IS NOT NULL OR f.listing_id IS NOT NULL THEN u.through END
      AS through,
    CASE WHEN w.stopped THEN 0 ELSE u.attempts END AS attempts,
    CASE WHEN NOT w.stopped THEN u.receipt END AS receipt,
    CASE WHEN NOT w.stopped THEN u.wait_us END AS wait_us,
    CASE WHEN NOT w.stopped THEN u.used_us END AS used_us,
    CASE WHEN NOT w.stopped OR u.state = 'UPDATED' THEN u.change END AS change),
    w.stopped AND u.change IS NOT NULL AND u.state = 'UPDATED' AS told FROM (
    SELECT onboarding_id AS work_id, listing_id, symbol, calendar_id, state, failure_code,
    raw_through AS through, 0 AS attempts, NULL::VARCHAR AS receipt, NULL::BIGINT AS wait_us,
    NULL::BIGINT AS used_us, epoch_us(updated_at) AS updated_us, NULL::VARCHAR AS change
    FROM current_universe_onboarding_listing
    UNION ALL BY NAME
    SELECT maintenance_id, listing_id, symbol, NULL AS calendar_id, state, failure_code,
    raw_through AS through, coalesce(attempt_count, 0) AS attempts,
    CASE WHEN retry_grant_wait_until IS NOT NULL THEN retry_grant_receipt_hash END AS receipt,
    CASE WHEN retry_grant_receipt_hash IS NOT NULL THEN epoch_us(retry_grant_wait_until) END
      AS wait_us,
    epoch_us(retry_grant_consumed_at) AS used_us, epoch_us(updated_at) AS updated_us,
    change_json AS change, maintenance_id AS work_id FROM current_universe_maintenance_listing
  ) u JOIN work w USING (work_id)
  LEFT JOIN fetched f ON f.onboarding_id = u.work_id AND f.listing_id = u.listing_id
)"""
"""Each operation and each of its companies, whichever its kind; a stopped one's begin anew, but for
those whose rows are `fetched`, which wait for their audit."""
_UNIT: Final = [
    "listing_id",
    "symbol",
    "calendar_id",
    "state",
    "failure_code",
    "through",
    "attempts",
    "receipt",
    "wait_us",
    "used_us",
    "updated_us",
    "told",
]
"""What the text of an operation taken over says of a company, in its order."""
_TOLD: Final = f"""
WITH {_WORK}, taken AS (
  SELECT work_id, count(*) AS companies,
  to_json(list(json_array({", ".join(_UNIT)}) ORDER BY listing_id))::VARCHAR AS listed,
  coalesce(string_agg(to_json(listing_id)::VARCHAR || ':' || change, ',' ORDER BY listing_id)
    FILTER (WHERE change IS NOT NULL), '') AS changes
  FROM unit GROUP BY work_id
), told AS (
  SELECT w.created_at AS began, w.work_id, 0 AS step, w.created_at AS hour,
  '{TAKEN_OVER}' AS type, epoch_us(w.updated_at) AS occurred_us,
  json_object('kind', w.kind, 'candidate_hash', w.candidate_hash, 'manifest_id', w.manifest_id,
    'manifest_revision', w.manifest_revision, 'history_start', w.history_start::VARCHAR,
    'as_of_session', w.as_of_session::VARCHAR, 'listed',
    coalesce(json_array_length(w.candidate, '$.candidates'), t.companies, 0)::BIGINT,
    'lifecycle', CASE WHEN w.stopped THEN 'BLOCKED' ELSE w.lifecycle END,
    'quality_hash', CASE WHEN NOT w.stopped THEN w.quality_hash END,
    'taken_manifest_id', CASE WHEN NOT w.stopped THEN w.taken_id END,
    'taken_manifest_revision', CASE WHEN NOT w.stopped THEN w.taken_revision END,
    'companies', coalesce(t.companies, 0), 'created_us', epoch_us(w.created_at))::VARCHAR AS attrs,
  '{{"candidate":' || coalesce(w.candidate, 'null') || ',"changes":{{' || coalesce(t.changes, '')
    || '}},"companies":' || coalesce(t.listed, '[]') || '}}' AS text
  FROM work w LEFT JOIN taken t USING (work_id)
  UNION ALL
  SELECT w.created_at, w.work_id, 1, d.created_at, 'list_work.put_off', epoch_us(d.created_at),
  json_object('retry_id', deferred_retry_id, 'failure_code', d.failure_code,
    'retry_us', epoch_us(retry_after_at), 'observed_workers', observed_workers,
    'next_workers', next_workers, 'companies_hash', affected_listing_set_hash,
    'policy_hash', transport_policy_hash)::VARCHAR, NULL
  FROM current_universe_hydration_deferred d JOIN work w ON w.work_id = d.onboarding_id
  UNION ALL
  SELECT w.created_at, w.work_id, 2, d.created_at, 'list_work.put_off_ended',
  epoch_us(d.resolved_at), json_object('retry_id', deferred_retry_id)::VARCHAR, NULL
  FROM current_universe_hydration_deferred d JOIN work w ON w.work_id = d.onboarding_id
  WHERE d.resolved_at IS NOT NULL
)
SELECT type, work_id AS subject, occurred_us, attrs, text
FROM told ORDER BY began, work_id, step > 0, hour, step, attrs
"""
"""The rows as events: each operation as it is taken over, then its waits in the order of their
hours, each with its end."""
_WAS: Final = f"WITH {_WORK} " + " UNION ALL ".join(
    (
        said(
            "operations",
            "work",
            *("work_id", "kind", "candidate_hash", "json(candidate)", "manifest_id"),
            *("manifest_revision", "history_start", "as_of_session"),
            "CASE WHEN stopped THEN 'BLOCKED' ELSE lifecycle END",
            *(
                f"CASE WHEN NOT stopped THEN {name} END"
                for name in ("quality_hash", "taken_id", "taken_revision")
            ),
            *("epoch_us(created_at)", "epoch_us(updated_at)"),
        ),
        said("companies", "unit", "work_id", *_UNIT, "json(change)"),
        said(
            "waits",
            "current_universe_hydration_deferred",
            *("onboarding_id", "deferred_retry_id", "failure_code", "epoch_us(retry_after_at)"),
            *("observed_workers", "next_workers", "affected_listing_set_hash"),
            *("transport_policy_hash", "epoch_us(created_at)", "epoch_us(resolved_at)"),
        ),
    )
)
"""What each old row says; a wait of an operation the store does not hold is told of nowhere."""
_OVER: Final = f"laid WHERE type = '{TAKEN_OVER}'"
_NOW: Final = " UNION ALL ".join(
    (
        said(
            "operations",
            _OVER,
            *("subject", "attrs->>'$.kind'", "attrs->>'$.candidate_hash'"),
            "nullif(text->'$.candidate', 'null')",
            *(
                f"attrs->>'$.{name}'"
                for name in (
                    *("manifest_id", "manifest_revision", "history_start", "as_of_session"),
                    *("lifecycle", "quality_hash", "taken_manifest_id", "taken_manifest_revision"),
                    "created_us",
                )
            ),
            "occurred_us",
        ),
        said(
            "companies",
            "(SELECT subject, unnest(from_json(text->'$.companies', '[\"JSON\"]')) AS one"
            f" FROM {_OVER}) c LEFT JOIN (SELECT subject AS whose, key AS listing, value AS change"
            f" FROM (SELECT * FROM {_OVER}), json_each(text, '$.changes'))"
            " ON whose = subject AND listing = one->>0",
            "subject",
            *(f"one->>{at}" for at in range(len(_UNIT))),
            "change",
        ),
        said(
            "waits",
            "laid p LEFT JOIN laid e ON e.type = 'list_work.put_off_ended'"
            " AND e.subject = p.subject AND e.attrs->>'$.retry_id' = p.attrs->>'$.retry_id'"
            " WHERE p.type = 'list_work.put_off'",
            "p.subject",
            *(
                f"p.attrs->>'$.{name}'"
                for name in (
                    *("retry_id", "failure_code", "retry_us", "observed_workers"),
                    *("next_workers", "companies_hash", "policy_hash"),
                )
            ),
            *("p.occurred_us", "e.occurred_us"),
        ),
    )
)
"""What the events laid down say of the same."""


def _beside(moving: Moving, _tables: told_move.Tables) -> told_move.Tables:
    """What the workspace wrote that no publication has taken yet, and the companies whose rows
    were fetched and not audited."""
    rows = _rows(moving)["prices"].select(["onboarding_id", "listing_id"])
    return told_move.apart(told_move.old_rows(moving.source, _WAITING), _WAITING) | {
        "fetched": rows.group_by(["onboarding_id", "listing_id"]).aggregate([])
    }


def _rows(moving: Moving) -> dict[str, pa.Table]:
    """What was fetched for the companies whose audit had not come, as an operation keeps it, of
    the workspace's store and of that of the companies asked about."""
    rows = _unaudited(moving.source)
    if moving.asked is None or not len((asked := _unaudited(moving.asked))["prices"]):
        return rows
    if not len(rows["prices"]):
        return asked
    return {name: pa.concat_tables([rows[name], asked[name]]) for name in _FETCHED}


def _unaudited(source: Callable[[], AbstractContextManager[Any]]) -> dict[str, pa.Table]:
    """Those rows of one store. One without the tables, or without a column of today's, has none:
    its companies are fetched again."""
    prices, actions = ((table, ("onboarding_id", *columns)) for table, columns in _FETCHED.values())
    with source() as store:
        if not all(
            {*columns} <= {name for name, _ in table_columns(store, table)}
            for table, columns in (prices, actions)
        ):
            return {
                name: pa.table(dict.fromkeys(columns, pa.array([], pa.string())))
                for name, (_, columns) in zip(_FETCHED, (prices, actions), strict=True)
            }
        return {
            "prices": store.sql(
                _UNAUDITED.format(", ".join(prices[1]), prices[0])
            ).to_arrow_table(),
            "actions": store.sql(
                _UNAUDITED.format(", ".join(actions[1]), actions[0])
            ).to_arrow_table(),
        }


_UNAUDITED: Final = """
SELECT {0} FROM {1} SEMI JOIN (
  SELECT onboarding_id, listing_id FROM current_universe_onboarding_listing
  JOIN current_universe_onboarding o USING (onboarding_id)
  JOIN (SELECT DISTINCT onboarding_id, listing_id FROM onboarding_raw_stage)
    USING (onboarding_id, listing_id)
  WHERE state IN ('RAW_READY', 'QUALITY_ELIGIBLE') AND o.lifecycle <> 'COMPLETED'
) USING (onboarding_id, listing_id)
"""
"""The rows of one table, of the companies that had been fetched and wait for their audit."""


def _carry(moving: Moving) -> None:
    """Lay down each operation as its events, and the rows it had fetched."""
    _FAMILY.carry(moving)
    for name, rows in _rows(moving).items():
        moving.keep(f"fetched-{name}", rows)


def _proof(moving: Moving) -> Iterator[tuple[store_move.Digest, store_move.Digest]]:
    """What the old rows say, and what was laid down of them."""
    yield from _FAMILY.proof(moving)
    for name, rows in _rows(moving).items():
        with store_move.beside(was=rows, now=moving.kept(f"fetched-{name}")) as both:
            yield store_move.digest(both, "FROM was"), store_move.digest(both, "FROM now")


def _take(moving: Moving) -> None:
    """Tell the log of the operations, then keep the rows of each company that still waits for its
    audit and has none in the operation's folder, as after a stop between the two."""
    _FAMILY.take(moving)
    laid = {name: moving.kept(f"fetched-{name}") for name in _FETCHED}
    works = ListWork(moving.workspace_id)
    for work in works.sessions() if len(laid["prices"]) else ():
        own = {
            name: rows.filter(pc.equal(rows["onboarding_id"], work)) for name, rows in laid.items()
        }
        if not len(own["prices"]):
            continue
        files = OperationFiles(moving.workspace_id, work)
        stand = standing(files.waiting("prices", "fetched"), None)
        waits = {
            one.listing_id: one.updated_us
            for one in works.companies(work)
            if one.state == "RAW_READY" and one.listing_id not in stand
        }
        if waits:
            whose = pa.array(waits, pa.string())
            files.keep_in_move(
                (
                    Laid(
                        *(name, "fetched"),
                        rows.filter(pc.is_in(rows["listing_id"], whose)).drop_columns(
                            "onboarding_id"
                        ),
                        tuple(sorted(waits)),
                    )
                    for name, rows in own.items()
                ),
                at_us=max(waits.values()),
                rehearsing=moving.port().rehearsing,
            )


def _stood(step: told_move.Step, held: Sequence[told_move.Step]) -> bool:
    """An operation that had not ended says only where it stood, and a wait the log has says
    nothing more."""
    return step in held or (step.type == TAKEN_OVER and step.attrs["lifecycle"] != "COMPLETED")


WORK: Final = told_move.Told(
    *("list-work", _COLUMNS, EVENTS, _TOLD, _WAS, _NOW), beside=_beside, stood=_stood
)
_FAMILY: Final = WORK.family()


def moved_family() -> MovedFamily:
    """The family these five tables move in, together, and the two of what a list being taken in
    had fetched, whose rows an operation keeps in its folder until their audit."""
    tables = (*_FAMILY.tables, *(table for table, _columns in _FETCHED.values()))
    return _FAMILY._replace(tables=tables, carry=_carry, proof=_proof, take=_take)


__all__ = ["WORK", "moved_family"]
