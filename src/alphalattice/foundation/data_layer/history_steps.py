"""What the log holds of how a work was done, beside its calls (`breakdown.goal_trace`): each Task
with what its plan says it reads, each strategy file tried, what its readers were handed and wrote,
what the person was asked and what the work's own notes say it learnt."""

from __future__ import annotations

import json
from collections.abc import Sequence
from os.path import normcase
from typing import Any, Final

from alphalattice.foundation.data_layer.history_file_tries import SAID_IN_SCRIPTS
from alphalattice.foundation.data_layer.log import HostLog

_PAYLOAD: Final = "$.input.payload"
_PLAN: Final = f"{_PAYLOAD}.plan"
_AUTHORITY: Final = f"{_PLAN}.authority"
_PROGRAM: Final = f"{_PAYLOAD}.program"
_PLANNED: Final[dict[str, tuple[str, ...]]] = {
    "companies": (
        f"{_PLAN}.listing_count",
        f"{_PROGRAM}.listing_count",
        f"{_PAYLOAD}.entity_count",
    ),
    "days": (f"{_PLAN}.source_session_count", f"{_PROGRAM}.formation_count"),
    "first": (f"{_AUTHORITY}.sessions[0]", f"{_PROGRAM}.formation_start"),
    "last": (
        f"{_AUTHORITY}.sessions[#-1]",
        f"{_PROGRAM}.formation_end",
        f"{_PLAN}.target_session",
        f"{_PLAN}.observed_through",
        f"{_PLAN}.decision_sessions[#-1]",
    ),
    "ahead": (f"{_PLAN}.document.factor.prediction_horizon_sessions",),
    "model": (f"{_PLAN}.document.alpha.component_recipe_id", f"{_PLAN}.component_ids[0]"),
    "held": (f"{_PLAN}.request.top_k",),
}
"""What a Task's plan says of what it reads: the first of these paths its record holds."""
_COUNTED: Final[dict[str, str]] = {
    "companies": f"{_AUTHORITY}.ordered_listing_ids",
    "days": f"{_AUTHORITY}.sessions",
    "factors": f"{_PLAN}.document.factor.factor_ids",
}
"""The lists of a plan a count is taken of, where it says none itself."""
_READS: Final = ", ".join(
    f"'{name}', coalesce("
    + ", ".join(
        [
            *(f"json_extract(k.record_json, '{path}')" for path in _PLANNED.get(name, ())),
            *(
                f"json_array_length(k.record_json, '{path}')"
                for path in (_COUNTED.get(name),)
                if path is not None
            ),
            "NULL",
            "NULL",
        ]
    )
    + ")"
    for name in dict.fromkeys((*_PLANNED, *_COUNTED))
)
_KEPT: Final = "CASE WHEN json_valid(x.text) THEN json(x.text) END"
"""A text kept as a document; nothing where its words were forgotten."""
_STEPS: Final = (
    "SELECT json_object("
    "'tasks', (SELECT json_group_array(json_object('id', k.task_id, 'kind', l.name,"
    f" 'study', json_extract(k.record_json, '{_PLAN}.program.kind'), 'lifecycle', k.lifecycle,"
    " 'failure', json_extract(k.record_json, '$.failure_code'), 'asked_us', q.occurred_us,"
    " 'began_us', b.occurred_us, 'ended_us', e.occurred_us,"
    f" 'trial', json_extract(k.record_json, '{_PAYLOAD}.trial'),"
    f" 'reads', json_object({_READS})) ORDER BY k.requested_seq) FROM task k"
    " JOIN definition_lineage l ON l.definition_id = k.type_id"
    " JOIN event q ON q.seq = k.requested_seq LEFT JOIN event b ON b.seq = k.started_seq"
    " LEFT JOIN event e ON e.seq = k.ended_seq"
    " WHERE k.goal_id = ?1 OR k.task_id IN (SELECT t.task_id FROM trial_scope w"
    " JOIN trial t ON t.trial_id = w.trial_id WHERE w.goal_id = ?1)),"
    " 'tries', (SELECT json_group_array(json_object('trial', t.trial_id, 'state', t.state,"
    " 'asked_us', s.occurred_us, 'began_us', e.started_us, 'ended_us', e.occurred_us,"
    " 'chance', (SELECT p.confidence FROM prediction p WHERE p.trial_id = t.trial_id LIMIT 1),"
    f" 'scripts', {SAID_IN_SCRIPTS})"
    " ORDER BY s.seq) FROM hypothesis h JOIN event s ON s.seq = h.stated_seq"
    " LEFT JOIN trial own ON own.hypothesis_id = h.hypothesis_id JOIN trial t"
    " ON t.trial_id = coalesce(own.trial_id, json_extract(s.attrs, '$.trial_id'))"
    " LEFT JOIN event e ON e.seq = t.ended_seq WHERE h.goal_id = ?1),"
    " 'answers', (SELECT json_group_array(json_object('at_us', e.occurred_us,"
    f" 'folder', json_extract(e.attrs, '$.folder'), 'said', {_KEPT}) ORDER BY e.seq)"
    " FROM event e LEFT JOIN event_text x ON x.seq = e.seq"
    " WHERE e.type = 'road.answer' AND json_extract(e.attrs, '$.goal_id') = ?1),"
    " 'folders', (SELECT json_group_array(DISTINCT json_array("
    "json_extract(x.text, b.path || '.bundle_directory'), b.atom)) FROM event e"
    " JOIN event_text x ON x.seq = e.seq, json_tree(x.text) b"
    " WHERE e.type = 'road.checkpoint' AND b.key = 'bundle_reference'"
    " AND e.subject_id IN (SELECT a.subject_id FROM event a WHERE a.type = 'road.answer'"
    " AND json_extract(a.attrs, '$.goal_id') = ?1)),"
    " 'handed', (SELECT json_group_array(json_object("
    "'kind', json_extract(e.attrs, '$.subject.message_kind'),"
    " 'by', json_extract(e.attrs, '$.subject.role'),"
    " 'to', json_extract(e.attrs, '$.subject.recipient_role'),"
    " 'bundle', json_extract(e.attrs, '$.subject.bundle_reference'),"
    " 'trace', e.trace_id, 'at_us', e.occurred_us) ORDER BY e.seq) FROM event e"
    " WHERE e.type = 'agent.activity' AND json_extract(e.attrs, '$.goal_id') = ?1"
    " AND json_extract(e.attrs, '$.subject.input_channel') = 'PRODUCT_REVIEW'),"
    " 'asked', (SELECT json_group_array(json_object('code', json_extract(e.attrs, '$.code'),"
    " 'state', json_extract(e.attrs, '$.state'), 'trace', e.trace_id, 'at_us', e.occurred_us)"
    " ORDER BY e.seq) FROM event e WHERE e.type = 'person.question'"
    " AND (json_extract(e.attrs, '$.goal_id') = ?1"
    " OR e.trace_id IN (SELECT value FROM json_each(?2)))),"
    " 'notes', (SELECT json_group_array(json_object('trace', e.trace_id, 'at_us', e.occurred_us,"
    f" 'said', {_KEPT}) ORDER BY e.seq) FROM event e LEFT JOIN event_text x ON x.seq = e.seq"
    " WHERE e.type = 'review.completed' AND e.subject_id = ?1),"
    " 'refused', (SELECT json_group_array(json_object('trace', e.trace_id,"
    " 'code', json_extract(e.attrs, '$.failure_code'))) FROM event e"
    " WHERE e.type = 'request.refused' AND e.trace_id IN (SELECT value FROM json_each(?2))),"
    " 'floors', (SELECT json_group_array(DISTINCT json_extract(e.attrs, '$.subject.reference'))"
    " FROM event e WHERE e.type = 'agent.activity' AND json_extract(e.attrs, '$.goal_id') = ?1"
    " AND json_extract(e.attrs, '$.subject.input_channel') = 'PRODUCT_COMMITTEE'))"
)


def steps_kept(log: HostLog, goal: str, traces: Sequence[str]) -> dict[str, list[Any]]:
    """What was done for `goal`, in one statement, each list in the order it was recorded.

    Args:
        log: The Host's log.
        goal: The goal's id.
        traces: The traces of its calls, which an answer and a question came in by.

    Returns:
        `tasks`, each with what its plan says it `reads` and the `trial` it judges; `tries`, the
        strategy files it asked for, with the `chance` its agent gave each and how many versions it
        said its `scripts` compared before; `answers`, what each of
        its readers wrote, by its `bundle`; `handed`, what each was handed and gave back; `asked`,
        the questions put to the person and when they were answered; `notes`, the reviews written of
        it; `refused`, why each refused call was; and `floors`, the committees that sat for it.
    """
    found = log.read(_STEPS, (goal, json.dumps(list(traces))))
    held: dict[str, list[Any]] = json.loads(found[0][0])
    # the road says which bundle it put in a folder, and an answer the folder it came back in
    bundles = {normcase(folder): bundle for folder, bundle in held.pop("folders") if folder}
    held["answers"] = [one | {"bundle": bundles.get(one.pop("folder"))} for one in held["answers"]]
    return held


__all__ = ["steps_kept"]
