"""The earlier releases' three tables of a workspace's Panels, brought to the log.

A receipt is the event that names a Panel, the active binding the one that put it in use, and a
snapshot the event of its publication with, where it was replaced, refused or let go of its files,
one of each. The file of how the snapshots stand was worked out from them, but a refusal was
written to it first. Where it says of a snapshot what is stricter than its row, that is told after
the row's, as an event of its own (`told_by`), at the row's last hour, since the file has none.
"""

from __future__ import annotations

from typing import Final

import pyarrow as pa

from alphalattice.control.workspace_runtime.artifacts import (
    PANEL_LIFECYCLES,
    PANEL_PLACE,
    stated_panel_lifecycles,
)
from alphalattice.foundation.data_layer.panels import EVENTS
from alphalattice.foundation.data_layer.store_move import MovedFamily, Moving, documents
from alphalattice.foundation.data_layer.told_move import Step, Tables, Told, said

_BUILT: Final = "panel_materialization_receipt"
_IN_USE: Final = "active_feature_panel_binding"
_PUBLISHED: Final = "feature_panel_snapshot_manifest"
_MADE_FROM: Final = ("manifest_revision", "sector_revision", "catalog_hash", "spy_revision")
_COLUMNS: Final = {
    _BUILT: (
        "receipt_hash market_profile_id manifest_revision sector_revision catalog_hash"
        " spy_revision policy_hash panel_binding_hash panel_content_hash history_start"
        " as_of_session row_count availability_count admission_summary_json temporal_risk_json"
        " source_state_hash temporal_identity_hash knowledge_cutoff_at observed_at"
    ),
    _IN_USE: (
        "market_profile_id manifest_revision sector_revision catalog_hash spy_revision"
        " policy_hash panel_hash panel_binding_hash panel_content_hash history_start"
        " as_of_session materialization_receipt_hash admission_summary_hash temporal_risk_hash"
        " temporal_identity_hash source_state_hash knowledge_cutoff_at activated_at"
    ),
    _PUBLISHED: (
        "snapshot_hash panel_binding_hash panel_content_hash manifest_uri metadata_hash"
        " history_start as_of_session knowledge_cutoff_at temporal_identity_hash"
        " active_listing_count chunk_count lifecycle lifecycle_reason lifecycle_updated_at"
        " physical_availability eviction_plan_hash created_at"
    ),
}


def _same(names: tuple[str, ...]) -> str:
    """The columns an event has under the names the table had them by."""
    return ", ".join(f"'{name}', {name}" for name in names)


_PANEL: Final = (
    *(*_MADE_FROM, "policy_hash", "panel_binding_hash", "panel_content_hash", "history_start"),
    *("as_of_session", "source_state_hash", "temporal_identity_hash"),
)
_USED: Final = (
    *(*_PANEL, "panel_hash", "materialization_receipt_hash", "admission_summary_hash"),
    "temporal_risk_hash",
)
_SNAPSHOT: Final = (
    *("panel_content_hash", "manifest_uri", "metadata_hash", "history_start", "as_of_session"),
    *("temporal_identity_hash", "active_listing_count", "chunk_count"),
)
_WHOLE: Final = f"""(SELECT s.* REPLACE (
    coalesce(s.panel_binding_hash, (SELECT any_value(p.panel_binding_hash) FROM {_IN_USE} p
      WHERE s.panel_content_hash = p.panel_content_hash AND s.as_of_session = p.as_of_session
        AND s.knowledge_cutoff_at = p.knowledge_cutoff_at
        AND s.temporal_identity_hash = p.temporal_identity_hash)) AS panel_binding_hash,
    coalesce(s.lifecycle, 'ACTIVE') AS lifecycle,
    coalesce(s.physical_availability, 'AVAILABLE') AS physical_availability,
    coalesce(s.lifecycle_updated_at, s.created_at) AS lifecycle_updated_at)
  FROM {_PUBLISHED} s)"""
"""The snapshots, a binding an older store left out taken from the Panel in use it is of."""
_BY_STRICTNESS: Final = "['ACTIVE', 'SUPERSEDED', 'QUARANTINED']"
_BOTH: Final = f"""(SELECT s.*, f.* EXCLUDE (snapshot_hash),
    greatest(s.created_at, s.lifecycle_updated_at) AS last_at,
    coalesce(list_position({_BY_STRICTNESS}, f.filed_state)
      > list_position({_BY_STRICTNESS}, s.lifecycle), false) AS state_stricter,
    coalesce(s.physical_availability = 'AVAILABLE' AND f.filed_files <> 'AVAILABLE', false)
      AS files_stricter
  FROM {_WHOLE} s LEFT JOIN filed f USING (snapshot_hash))"""
"""The snapshots with what the file says of each, and whether that is the stricter."""
_BY_THE_FILE: Final = f"'told_by', '{PANEL_LIFECYCLES}'"
_CUTOFF: Final = "'knowledge_cutoff_us', epoch_us(knowledge_cutoff_at)"
_TOLD: Final = f"""
WITH published AS {_BOTH}, told AS (
  SELECT epoch_us(observed_at) AS occurred_us, 0 AS step, 'feature_panel.built' AS type,
    receipt_hash AS subject, json_object('market_profile', market_profile_id, {_same(_PANEL)},
    'row_count', row_count, 'availability_count', availability_count,
    'admission', admission_summary_json::JSON, 'temporal_risk', temporal_risk_json::JSON,
    {_CUTOFF})::VARCHAR AS attrs
  FROM {_BUILT}
  UNION ALL
  SELECT epoch_us(activated_at), 1, 'feature_panel.activated', market_profile_id,
    json_object({_same(_USED)}, {_CUTOFF})::VARCHAR FROM {_IN_USE}
  UNION ALL
  SELECT epoch_us(created_at), 2, 'feature_panel.published', snapshot_hash,
    json_object('panel_binding_hash', panel_binding_hash, {_same(_SNAPSHOT)}, {_CUTOFF},
    'state', 'ACTIVE')::VARCHAR FROM published
  UNION ALL
  SELECT epoch_us(lifecycle_updated_at), 3, 'feature_panel.moved', snapshot_hash,
    json_object('state', lifecycle, 'reason', lifecycle_reason)::VARCHAR
  FROM published WHERE lifecycle <> 'ACTIVE'
  UNION ALL
  SELECT epoch_us(lifecycle_updated_at), 4, 'feature_panel.files_checked', snapshot_hash,
    json_object('files', physical_availability, 'eviction_plan_hash', eviction_plan_hash)::VARCHAR
  FROM published WHERE physical_availability <> 'AVAILABLE'
  UNION ALL
  SELECT epoch_us(last_at), 5, 'feature_panel.moved', snapshot_hash,
    json_object('state', filed_state, 'reason', filed_reason, {_BY_THE_FILE})::VARCHAR
  FROM published WHERE state_stricter
  UNION ALL
  SELECT epoch_us(last_at), 6, 'feature_panel.files_checked', snapshot_hash,
    json_object('files', filed_files, 'eviction_plan_hash', filed_plan, {_BY_THE_FILE})::VARCHAR
  FROM published WHERE files_stricter
)
SELECT type, subject, occurred_us, attrs, NULL::VARCHAR AS text FROM told
ORDER BY occurred_us, step, type, subject
"""
"""The rows as events by their hours; of one hour, what began before what it ended by."""


def _attrs(names: tuple[str, ...], of: str = "attrs") -> tuple[str, ...]:
    return tuple(f"{of}->>'$.{name}'" for name in names)


def _last(kind: str) -> str:
    """What the last event of a kind says of the snapshot `p`: how it stands after them all."""
    return (
        "(SELECT arg_max(l.attrs, l.place) FROM laid l WHERE l.subject = p.subject"
        f" AND l.type = 'feature_panel.{kind}')"
    )


_COUNTED: Final = ("row_count", "availability_count", "knowledge_cutoff_us")
_WAS: Final = " UNION ALL ".join(
    (
        said(
            "built",
            _BUILT,
            *("receipt_hash", "epoch_us(observed_at)", "market_profile_id", *_PANEL),
            *("row_count", "availability_count", "epoch_us(knowledge_cutoff_at)"),
            *("json(admission_summary_json)", "json(temporal_risk_json)"),
        ),
        said(
            "in use",
            _IN_USE,
            *("market_profile_id", "epoch_us(activated_at)", *_USED),
            "epoch_us(knowledge_cutoff_at)",
        ),
        said(
            "published",
            f"{_BOTH} s",
            *("snapshot_hash", "epoch_us(created_at)", "panel_binding_hash", *_SNAPSHOT),
            *("epoch_us(knowledge_cutoff_at)", "lifecycle", "physical_availability"),
            "if(lifecycle = 'ACTIVE', NULL, lifecycle_reason)",
            "if(lifecycle = 'ACTIVE', NULL, epoch_us(lifecycle_updated_at))",
            "if(physical_availability = 'AVAILABLE', NULL, eviction_plan_hash)",
            *("if(state_stricter, filed_state, lifecycle)",),
            "if(state_stricter, filed_reason, if(lifecycle = 'ACTIVE', NULL, lifecycle_reason))",
            "if(files_stricter, filed_files, physical_availability)",
        ),
    )
)
"""What each old row says; of a snapshot also how it stands by the stricter of row and file."""
_NOW: Final = " UNION ALL ".join(
    (
        said(
            "built",
            "laid WHERE type = 'feature_panel.built'",
            *("subject", "occurred_us", *_attrs(("market_profile", *_PANEL, *_COUNTED))),
            *("json(attrs->'$.admission')", "json(attrs->'$.temporal_risk')"),
        ),
        said(
            "in use",
            "laid WHERE type = 'feature_panel.activated'",
            *("subject", "occurred_us", *_attrs((*_USED, "knowledge_cutoff_us"))),
        ),
        said(
            "published",
            "laid p LEFT JOIN laid m ON m.subject = p.subject AND m.type = 'feature_panel.moved'"
            " AND m.attrs->>'$.told_by' IS NULL"
            " LEFT JOIN laid f ON f.subject = p.subject AND f.type = 'feature_panel.files_checked'"
            " AND f.attrs->>'$.told_by' IS NULL"
            " WHERE p.type = 'feature_panel.published'",
            *("p.subject", "p.occurred_us"),
            *_attrs(("panel_binding_hash", *_SNAPSHOT, "knowledge_cutoff_us"), "p.attrs"),
            "coalesce(m.attrs->>'$.state', p.attrs->>'$.state')",
            "coalesce(f.attrs->>'$.files', 'AVAILABLE')",
            *("m.attrs->>'$.reason'", "m.occurred_us", "f.attrs->>'$.eviction_plan_hash'"),
            f"coalesce({_last('moved')}->>'$.state', 'ACTIVE')",
            f"{_last('moved')}->>'$.reason'",
            f"coalesce({_last('files_checked')}->>'$.files', 'AVAILABLE')",
        ),
    )
)
"""What the events laid down say of the same."""


def _stood(step: Step, _held: object) -> bool:
    """The Panel in use, and how a snapshot stood: the log may have gone on from there."""
    return step.type != "feature_panel.built" and step.type != "feature_panel.published"


FOLDER: Final = PANEL_PLACE.as_posix()
"""Where the file of how the snapshots stand lay, alone beside the folders of documents."""
_FILED: Final = {
    "snapshot_hash": "snapshot_hash",
    "filed_state": "lifecycle",
    "filed_reason": "reason",
    "filed_files": "physical_availability",
    "filed_plan": "eviction_plan_hash",
}


def _filed(moving: Moving, _tables: Tables) -> Tables:
    """What the file says of each snapshot; nothing where there is none.

    Raises:
        ValueError: It is not as it was written, so a refusal it told may be lost.
    """
    path = moving.home / FOLDER / PANEL_LIFECYCLES
    said_: list[dict[str, object]] = []
    if path.is_file():
        try:
            stated = stated_panel_lifecycles(path.read_bytes())["snapshots"]
            said_ = [{name: one[old] for name, old in _FILED.items()} for one in stated]
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(
                f"{FOLDER}/{PANEL_LIFECYCLES} is not as it was written, so whether it refused a"
                " Panel is not known; a data update with the release that wrote it writes it again"
            ) from error
    return {"filed": pa.Table.from_pylist(said_, pa.schema(dict.fromkeys(_FILED, pa.string())))}


PANELS: Final = Told(
    "panel-names", _COLUMNS, EVENTS, _TOLD, _WAS, _NOW, beside=_filed, stood=_stood
)


def moved_family() -> MovedFamily:
    """The family these tables move in, with the file, which goes."""
    told = PANELS.family()

    def carry(moving: Moving) -> None:
        others = {path.name for path, _ in documents(moving.home, FOLDER)} - {PANEL_LIFECYCLES}
        if others:
            raise ValueError(
                f"{FOLDER} holds {', '.join(sorted(others))}, which nothing here reads"
            )
        told.carry(moving)

    return told._replace(tables=(*told.tables, FOLDER), carry=carry)


__all__ = ["FOLDER", "PANELS", "moved_family"]
