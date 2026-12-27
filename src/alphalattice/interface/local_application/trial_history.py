"""One research trial's events, recorded beside what the workflow writes today.

A sealed run is a trial: its selection (the universe, the snapshot and the session window up to
the decision cutoff), its recipe (the Desk kind and the sealed method and parameter identities),
its registration before the Desk runs, its start, its execution evidence as its artifact and its
end. Each is a small event through the Host's history; nothing here reads or writes a result.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any

from alphalattice.capabilities.domain_contracts.environment import package_versions
from alphalattice.control.research_program.authoring.dispatcher import SealedSubmission
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.kernel.clock import wall_time_ns
from alphalattice.protocols.actor_execution.contracts import ActorKind
from alphalattice.protocols.research_authoring.contracts import (
    ResearchExecutionEvidence,
    ResearchMeasure,
)

_ACTORS = {ActorKind.HUMAN: "person", ActorKind.HOST_FALLBACK: "host"}


@dataclass(frozen=True)
class Trial:
    """A registered trial: its id, its span, its actor and when it started."""

    trial_id: str
    span: str
    actor: tuple[str, str]
    started_us: int
    trace: str


def started(sealed: SealedSubmission) -> Trial | None:
    """Record the trial's selection, recipe, registration and start; None outside a Host."""
    envelope, program, binding = sealed.envelope, sealed.program, sealed.binding
    actor = (_ACTORS.get(binding.actor_kind, "agent"), binding.actor_id)
    cutoff = envelope.sessions.as_of
    if not history.recording():
        return None
    window = {
        "cutoff_us": cutoff.selection_cutoff_us,
        "universe": envelope.universe_handle,
        "valid_from": envelope.sessions.start.isoformat(),
        "valid_to": envelope.sessions.end.isoformat(),
        "spec": {
            "snapshot": envelope.data_snapshot_handle,
            "as_of": cutoff.model_dump(mode="json"),
        },
    }
    selection = history.selection(window, actor=actor)
    params = {
        "method_binding": program.method_binding_hash,
        "parameter_domain": program.parameter_domain_hash,
        "desk_program": program.desk_program_hash,
    }
    history.define("method", program.kind, f"The {program.kind} Desk's sealed research program.")
    recipe = history.recipe(program.kind, params, actor=actor)
    if selection is None or recipe is None:  # deferred between the calls: nothing records
        return None
    trial = uuid7()
    registered = {
        "selection_id": selection,
        "recipe_key": recipe,
        "seeds": [envelope.determinism.seed],
        "product_version": _product_version(),
        "task_id": sealed.task_id,
        "context": {"program": program.program_hash, "sessions": len(program.resolved_sessions)},
    }
    if sealed.hypothesis_id is not None:  # one of this workspace's; its goal is the trial's
        history.hypothesis_goal(sealed.hypothesis_id)
        registered["hypothesis_id"] = sealed.hypothesis_id
    trace = secrets.token_hex(16)
    cause = history.record(
        "trial.registered", ("trial", trial), registered, actor=actor, trace=trace
    )
    span = secrets.token_hex(8)
    now = wall_time_ns() // 1000
    history.record(
        "trial", ("trial", trial), phase="started", span=span, cause=cause, actor=actor, trace=trace
    )
    return Trial(trial, span, actor, now, trace)


def ended(
    trial: object,
    evidence: ResearchExecutionEvidence | None,
    *,
    reused: bool = False,
    measures: tuple[ResearchMeasure, ...] = (),
) -> None:
    """Record the trial's end: completed with its evidence as its artifact, or failed. Evidence
    this run produced is its own artifact, whatever its bytes, and holds what the run measured;
    evidence `reused`, an earlier run's read back (or a Desk's reuse disposition), stays the
    artifact of the trial that produced it, named here only when none in this workspace holds it."""
    if not isinstance(trial, Trial):  # no Host: `started` recorded nothing
        return
    subject = ("trial", trial.trial_id)
    ending: dict[str, Any] = {
        "span": trial.span,
        "actor": trial.actor,
        "started_us": trial.started_us,
        "trace": trial.trace,
    }
    if evidence is None:
        history.record("trial", subject, phase="failed", **ending)
        return
    digest = evidence.evidence_hash
    exists = (  # in this trial's workspace: another workspace's equal evidence is its own draw
        "SELECT 1 FROM artifact a JOIN trial_scope t ON t.trial_id = a.trial_id"
        " WHERE a.content_digest = ?"
        " AND t.workspace_id = (SELECT workspace_id FROM trial_scope WHERE trial_id = ?)"
    )
    produced = {
        "type": history.EVIDENCE_TYPE,
        "type_version": history.version("artifact_type", history.EVIDENCE_TYPE),
        "identity_kind": "content",
        "storage": "none",  # its body is the workspace's evidence store's, not the data root's
        "meaning": f"{evidence.kind} evidence of program {evidence.program_hash[:12]}",
        "trial_id": trial.trial_id,
        "content_digest": digest,
        "row_count": len(evidence.artifact_uris),
    }
    artifact = ("artifact", uuid7())
    if reused or evidence.disposition != "COMPUTED":
        new = history.record_new(
            exists,
            (digest, trial.trial_id),
            "artifact.produced",
            artifact,
            produced,
            actor=trial.actor,
        )
    else:  # equal bytes from two runs are two artifacts: equality is never reuse
        new = history.record("artifact.produced", artifact, produced, actor=trial.actor)
        if measures:
            told = [
                (name, history.version("metric", name) or 1, dims, value)
                for name, dims, value in measures
            ]
            result = {"measures": told}
            history.record("result.recorded", artifact, result, actor=trial.actor)
    headline = artifact[1] if new is not None else None
    completed: dict[str, Any] = {"disposition": evidence.disposition}
    completed |= {"numerical_calls": evidence.numerical_call_count}
    if headline is not None:
        completed["result_artifact"] = headline
    history.record("trial", subject, completed, phase="completed", **ending)


def _product_version() -> str:
    ((_, version),) = package_versions(("alphalattice",))
    return str(version)
