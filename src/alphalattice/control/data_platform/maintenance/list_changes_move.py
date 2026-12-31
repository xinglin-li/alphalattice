"""The earlier releases' four tables of a stock list's changes, brought to the log.

Each reading of a list's source is an event. A change is told as it went: proposed, approved, in
force, each at its own hour. What a change asked of the research on the list is told with how far
that had come. The list that waits says no hour of its own: it was kept at its source's last
reading.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alphalattice.foundation.data_layer import told_move
from alphalattice.foundation.data_layer.store_move import MovedFamily
from alphalattice.foundation.data_layer.told_move import said
from alphalattice.foundation.market_data_ops.storage import list_changes
from alphalattice.foundation.research_foundation.storage import repository

_COLUMNS: Final = {
    "manifest_transition": (
        "transition_id market_profile_id prior_manifest_revision next_manifest_revision"
        " membership_fingerprint additions_json removals_json lifecycle approved_at activated_at"
        " created_at renamed_json approved_by_json"
    ),
    "feature_universe_rebuild_requirement": (
        "transition_id prior_manifest_revision next_manifest_revision lifecycle created_at"
        " updated_at panel_snapshot_hash factor_result_hash factor_slate_hash"
        " execution_outcome_hash foundation_hash revision_marker_hash failure_code"
    ),
    "universe_source_observation": (
        "observation_hash market_profile_id observed_at previous_observed_at"
        " candidate_membership_hash source_identity_hash first_eligible_session"
    ),
    "universe_waiting_list": "market_profile_id candidate_manifest_json read_on_json settled",
}
_LAST_READ: Final = (
    "coalesce((SELECT max(epoch_us(observed_at)) FROM universe_source_observation o"
    " WHERE o.market_profile_id = w.market_profile_id), 0)"
)
_BUILT: Final = {
    "panel_hash": "panel_snapshot_hash",
    "factor_result_hash": "factor_result_hash",
    "factor_slate_hash": "factor_slate_hash",
    "outcome_hash": "execution_outcome_hash",
    "foundation_hash": "foundation_hash",
    "marker_hash": "revision_marker_hash",
}
"""What a fulfilled rebuild says of each part, and the old column of it."""
_TOLD: Final = f"""
WITH told AS (
  SELECT epoch_us(observed_at) AS began, market_profile_id AS subject, 0 AS step,
  'list_source.read' AS type, epoch_us(observed_at) AS occurred_us,
  json_object('observation_hash', observation_hash, 'previous_us', epoch_us(previous_observed_at),
    'membership_hash', candidate_membership_hash, 'source_hash', source_identity_hash,
    'first_eligible_session', first_eligible_session::VARCHAR)::VARCHAR AS attrs,
  NULL::VARCHAR AS text
  FROM universe_source_observation
  UNION ALL
  SELECT {_LAST_READ}, market_profile_id, 1, 'list_waiting.kept', {_LAST_READ},
  json_object('read_on', json(read_on_json), 'settled', settled::BOOLEAN)::VARCHAR,
  candidate_manifest_json FROM universe_waiting_list w
  UNION ALL
  SELECT epoch_us(created_at), transition_id, 0, 'list_change.proposed', epoch_us(created_at),
  json_object('market_profile', market_profile_id, 'prior_manifest_revision',
    prior_manifest_revision, 'membership_fingerprint', membership_fingerprint)::VARCHAR,
  '{{"additions":' || additions_json || ',"removals":' || removals_json || ',"renamed":'
    || coalesce(renamed_json, '[]') || '}}'
  FROM manifest_transition
  UNION ALL
  SELECT epoch_us(created_at), transition_id, 1, 'list_change.approved', epoch_us(approved_at),
  '{{}}', approved_by_json FROM manifest_transition WHERE approved_at IS NOT NULL
  UNION ALL
  SELECT epoch_us(created_at), transition_id, 2, 'list_change.in_force', epoch_us(activated_at),
  json_object('lifecycle', lifecycle, 'manifest_revision', next_manifest_revision)::VARCHAR, NULL
  FROM manifest_transition WHERE activated_at IS NOT NULL
  UNION ALL
  SELECT epoch_us(created_at), transition_id, 3, 'foundation_rebuild.required',
  epoch_us(created_at), json_object('prior_manifest_revision', prior_manifest_revision,
    'manifest_revision', next_manifest_revision)::VARCHAR, NULL
  FROM feature_universe_rebuild_requirement
  UNION ALL
  SELECT epoch_us(created_at), transition_id, 4,
  'foundation_rebuild.' || CASE lifecycle WHEN 'RUNNING' THEN 'began' ELSE lower(lifecycle) END,
  epoch_us(updated_at), json_object('failure_code', failure_code,
    {", ".join(f"'{name}', {old}" for name, old in _BUILT.items())})::VARCHAR, NULL
  FROM feature_universe_rebuild_requirement WHERE lifecycle <> 'REQUIRED'
)
SELECT type, subject, occurred_us, attrs, text FROM told ORDER BY began, subject, step, attrs
"""
"""The rows as events: each subject's steps in their order, the subjects by their first hour."""
_WAS: Final = " UNION ALL ".join(
    (
        said(
            "readings",
            "universe_source_observation",
            *("observation_hash", "market_profile_id", "epoch_us(observed_at)"),
            *("epoch_us(previous_observed_at)", "candidate_membership_hash"),
            *("source_identity_hash", "first_eligible_session"),
        ),
        said(
            "waiting",
            "universe_waiting_list w",
            *("market_profile_id", "json(candidate_manifest_json)", "json(read_on_json)"),
            *("settled::BOOLEAN", _LAST_READ),
        ),
        said(
            "changes",
            "manifest_transition",
            *("transition_id", "market_profile_id", "prior_manifest_revision"),
            *("next_manifest_revision", "membership_fingerprint", "json(additions_json)"),
            *("json(removals_json)", "json(coalesce(renamed_json, '[]'))", "lifecycle"),
            *("epoch_us(created_at)", "epoch_us(approved_at)", "epoch_us(activated_at)"),
            "json(approved_by_json)",
        ),
        said(
            "rebuilds",
            "feature_universe_rebuild_requirement",
            *("transition_id", "prior_manifest_revision", "next_manifest_revision", "lifecycle"),
            *("epoch_us(created_at)", "epoch_us(coalesce(updated_at, created_at))"),
            *(*_BUILT.values(), "failure_code"),
        ),
    )
)
"""What each old row says."""
_NOW: Final = " UNION ALL ".join(
    (
        said(
            "readings",
            "laid WHERE type = 'list_source.read'",
            *("attrs->>'$.observation_hash'", "subject", "occurred_us", "attrs->>'$.previous_us'"),
            *("attrs->>'$.membership_hash'", "attrs->>'$.source_hash'"),
            "attrs->>'$.first_eligible_session'",
        ),
        said(
            "waiting",
            "laid WHERE type = 'list_waiting.kept'",
            *("subject", "json(text)", "json(attrs->'$.read_on')", "attrs->>'$.settled'"),
            "occurred_us",
        ),
        said(
            "changes",
            "laid p LEFT JOIN laid a ON a.subject = p.subject AND a.type = 'list_change.approved'"
            " LEFT JOIN laid f ON f.subject = p.subject AND f.type = 'list_change.in_force'"
            " WHERE p.type = 'list_change.proposed'",
            *("p.subject", "p.attrs->>'$.market_profile'", "p.attrs->>'$.prior_manifest_revision'"),
            *("f.attrs->>'$.manifest_revision'", "p.attrs->>'$.membership_fingerprint'"),
            *(f"json(p.text->'$.{name}')" for name in ("additions", "removals", "renamed")),
            "coalesce(f.attrs->>'$.lifecycle', CASE WHEN a.subject IS NULL THEN 'PROPOSED'"
            " ELSE 'ONBOARDING_IN_PROGRESS' END)",
            *("p.occurred_us", "a.occurred_us", "f.occurred_us", "json(a.text)"),
        ),
        said(
            "rebuilds",
            "laid r LEFT JOIN laid g ON g.subject = r.subject"
            " AND g.type IN ('foundation_rebuild.began', 'foundation_rebuild.fulfilled',"
            " 'foundation_rebuild.blocked') WHERE r.type = 'foundation_rebuild.required'",
            *("r.subject", "r.attrs->>'$.prior_manifest_revision'"),
            "r.attrs->>'$.manifest_revision'",
            "CASE g.type WHEN 'foundation_rebuild.began' THEN 'RUNNING'"
            " WHEN 'foundation_rebuild.fulfilled' THEN 'FULFILLED'"
            " WHEN 'foundation_rebuild.blocked' THEN 'BLOCKED' ELSE 'REQUIRED' END",
            *("r.occurred_us", "coalesce(g.occurred_us, r.occurred_us)"),
            *(f"g.attrs->>'$.{name}'" for name in (*_BUILT, "failure_code")),
        ),
    )
)
"""What the events laid down say of the same."""
_ON_ITS_WAY: Final = frozenset(
    {"list_waiting.kept", "foundation_rebuild.began", "foundation_rebuild.blocked"}
)


def _stood(step: told_move.Step, held: Sequence[told_move.Step]) -> bool:
    """The list that waited, and a rebuild that had not ended, say only where they stood."""
    return step in held or step.type in _ON_ITS_WAY


CHANGES: Final = told_move.Told(
    *("list-changes", _COLUMNS, list_changes.EVENTS | repository.EVENTS, _TOLD, _WAS, _NOW),
    stood=_stood,
)


def moved_family() -> MovedFamily:
    """The family these four tables move in, together."""
    return CHANGES.family()


__all__ = ["CHANGES", "moved_family"]
