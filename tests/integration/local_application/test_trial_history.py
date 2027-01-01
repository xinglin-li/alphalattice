"""A sealed research run inside a Host is a trial in the history, and the history replays."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.research_program.authoring.document import load_authoring_document
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    resolve_task_control_database,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import replay
from alphalattice.foundation.data_layer.project import differences
from alphalattice.foundation.data_layer.reading import experience, reading_session
from alphalattice.foundation.market_data_ops.storage import world
from alphalattice.protocols.actor_execution.contracts import ActorKind
from tests.integration.research_program.test_program_execution import _FIXTURE, _workflow
from tests.researcher_methodology_surface.real_workspace import build_real_risk_workspace
from tests.workspace_task_runner.task_control_support import task_contract

TEST_SOURCE = "src/alphalattice/interface/local_application/trial_history.py"


@pytest.mark.proves("local_application.research_runs_are_recorded_as_trials")
def test_a_run_and_its_rerun_are_two_trials_of_one_selection_and_recipe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rerun reusing a run's evidence is a trial without an artifact, and another run producing
    equal evidence is a trial with its own. What a run measured stands on its own evidence: a run
    that measured nothing reads as not measured, never as zero."""
    root = tmp_path / "data"
    # Its own copy of the Risk workspace: the chunks it counts below are only the golden's and
    # its own, never another test's writes into the shared session workspace (1208-W4-6).
    real_risk_workspace = build_real_risk_workspace(tmp_path / "risk")
    document = load_authoring_document(_FIXTURE.read_text(encoding="utf-8"))
    workflow: Any = _workflow(real_risk_workspace, tmp_path)
    who = {"actor_kind": ActorKind.HUMAN, "actor_id": "researcher"}
    workflow.preflight(document, **who)
    history.close_history()  # what the preflight asked of this process's own log
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(root))  # the Host's data root
    sealed = workflow.prepare(document, **who)
    history.open_history("w-risk", "risk", tmp_path)
    from alphalattice.control.product_host.composition.experience_read import read_experience
    from alphalattice.control.product_host.plugins.registry import BUILTIN_NATIVE_HOSTS
    from alphalattice.foundation.data_layer.telemetry import decode
    from alphalattice.interface.local_application import trial_history

    started = trial_history.started

    def native_observation(sealed):
        trial = started(sealed)
        fields = {
            "service.name": "codex",
            "conversation.id": "trial-session",
            "alphalattice.trial_id": trial.trial_id,
            "model": "synthetic-model",
            "gen_ai.usage.input_tokens": 15,
            "gen_ai.usage.cache_read.input_tokens": 3,
            "gen_ai.usage.cache_write.input_tokens": 0,
            "gen_ai.usage.output_tokens": 5,
        }
        body = {
            "resourceLogs": [
                {
                    "scopeLogs": [
                        {
                            "logRecords": [
                                {
                                    "attributes": [
                                        {
                                            "key": key,
                                            "value": {
                                                "intValue"
                                                if isinstance(value, int)
                                                else "stringValue": str(value)
                                            },
                                        }
                                        for key, value in fields.items()
                                    ]
                                }
                            ]
                        }
                    ]
                }
            ]
        }
        assert (
            history.receive_agent_telemetry(
                decode(
                    "logs",
                    json.dumps(body).encode(),
                    "application/json",
                    workspace_id="w-risk",
                    native_hosts={"codex": BUILTIN_NATIVE_HOSTS("codex").telemetry},
                )
            )
            == 1
        )
        return trial

    monkeypatch.setattr(trial_history, "started", native_observation)
    try:
        world.admit_universe(real_risk_workspace.workspace / "market-data.duckdb", "w-risk")
        registry = DuckDbTaskControlRegistry(
            resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
        )
        envelope, goal, plan = task_contract()
        task = registry.admit(
            input_envelope=envelope,
            goal=goal,
            plan=plan,
            observed_at=datetime(2026, 11, 16, tzinfo=UTC),
        ).record
        attributed = replace(sealed, hypothesis_id="h1", task_id=str(task.task_id))
        assert canonical_hash(sealed.document) == canonical_hash(attributed.document)
        assert sealed.program == attributed.program
        history.record("goal.set", ("goal", "g1"), {"title": "A goal"})
        history.record("hypothesis.stated", ("hypothesis", "h1"), {"goal_id": "g1"}, text="A claim")
        first = workflow.execute_prepared(attributed)
        again, _ = workflow.run_sealed(document, **who)
        read = {"candidate": "a", "horizon_sessions": 1, "names": "ranked"}
        other = read | {"candidate": "b"}  # long enough for a t, which is not the first one's
        kept, counted = read | {"sessions_together": 21}, read | {"sessions": "counted"}
        measured = (
            ("ic_mean", read | {"names": "all"}, 0.9),  # its screen included, and never its own
            ("ic_mean", read, 0.02),
            ("ic_t", kept, None),
            ("n_obs", counted, 20),
            ("ic_mean", other, 0.05),
            ("ic_t", other | {"sessions_together": 84}, 3.1),
            ("n_obs", other | {"sessions": "counted"}, 600),
        )
        last = trial_history.started(attributed)
        trial_history.ended(last, first, measures=measured)  # equal bytes, produced
        filters = ("goal_id", "experience_hypothesis", "experience_method", "experience_workspace")
        request = SimpleNamespace(**dict.fromkeys(filters), history_limit=25)
        shown = {
            row["trial_id"]: (row["prediction"], row["measures"])
            for row in read_experience(request)["trials"]
        }
        found = shown.pop(last.trial_id)
        assert found[0] == "MEASURED"
        told = [(m["metric"], m["version"], m["value"], json.loads(m["dims"])) for m in found[1]]
        told = [one for one in told if one[3]["candidate"] == "a"]
        assert told[1:] == [
            ("ic_mean", 1, 0.02, read),
            ("ic_t", 2, None, kept),  # another error than the first version's
            ("n_obs", 1, 20, counted),
        ]
        (own,) = history.read_study_measures(("ic_mean", "ic_t", "n_obs")).values()
        assert own == {
            "ic_mean": 0.02,
            "ic_t": None,
            "n_obs.counted": 20,
            "sessions_together": 21,
        }
        assert list(shown.values()) == [("NOT_MEASURED", None)] * 2
    finally:
        history.close_history()
    assert (first.disposition, again.numerical_call_count) == ("COMPUTED", 0)
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        trials = con.execute(
            "SELECT state, (SELECT a.content_digest FROM artifact a"
            " WHERE a.artifact_id = result_artifact)"
            ", seeds, s.goal_id, hypothesis_id, recipe_key, task_id"
            " FROM trial JOIN trial_scope s USING (trial_id) ORDER BY registered_seq"
        ).fetchall()
        assert [row[:5] for row in trials] == [
            ("completed", first.evidence_hash, "[0]", "g1", "h1"),
            ("completed", None, "[0]", None, None),
            ("completed", first.evidence_hash, "[0]", "g1", "h1"),
        ]
        assert trials[0][5] == trials[1][5]
        sums = con.execute(
            "SELECT attrs FROM event WHERE type = 'trial' AND phase = 'completed' ORDER BY seq"
        ).fetchall()
        assert [json.loads(row[0])["agent_telemetry"] for row in sums[:2]] == [
            {
                "status": "MEASURED",
                "model_seconds": None,
                "responses": 1,
                "input_tokens": 12,
                "cache_read_tokens": 3,
                "cache_write_tokens": 0,
                "output_tokens": 5,
            }
        ] * 2
        assert [row[6] for row in trials] == [str(task.task_id), None, str(task.task_id)]
        (trace_id,) = con.execute(
            "SELECT e.trace_id FROM trial t JOIN event e ON e.seq=t.registered_seq "
            "WHERE t.hypothesis_id='h1' ORDER BY t.registered_seq"
        ).fetchone()
        assert trace_id
        assert con.execute("SELECT task_id FROM task").fetchall() == [(str(task.task_id),)]
        assert con.execute("SELECT count(*) FROM selection").fetchone()[0] == 1
        assert (
            con.execute("SELECT cutoff_us FROM selection").fetchone()[0]
            == sealed.envelope.sessions.as_of.selection_cutoff_us
        )
        recipe = con.execute(
            "SELECT l.name FROM recipe r JOIN definition_lineage l ON l.definition_id = r.method_id"
        ).fetchall()
        assert recipe == [(first.kind,)]
        artifact = con.execute(
            "SELECT l.name, a.storage, a.trial_id IS NOT NULL FROM artifact a"
            " JOIN definition_lineage l ON l.definition_id = a.type_id ORDER BY a.artifact_id"
        )
        # Risk admits each return chunk the workspace keeps as it first reads it, and stores
        # one covariance artifact per formation. The two computed trials still each own their
        # evidence, and the reuse trial owns none. The array is the Panel's build receipts.
        kept = real_risk_workspace.artifact_root / "data-operations/risk-returns/chunks"
        assert artifact.fetchall() == (
            [("market_condition", "none", 0)]
            + [("risk_return", "table", 0)] * len(list(kept.glob("*.parquet")))
            + [("risk_covariance_formation", "table", 0)] * len(first.formation_sessions)
            + [("research_evidence", "none", 1)] * 2
            + [("array", "blob", 0)]
        )
        with closing(replay(con, tmp_path / "replayed.sqlite")) as target:
            assert differences(con, target) == []
    with closing(reading_session(root)) as view:
        assert view is not None
        row = next(r for r in experience(view, hypothesis="h1") if r["trace_id"] == trace_id)
        assert row["trial_id"] and len(experience(view, hypothesis="h1")) == 2
        assert row["task_id"] == str(task.task_id)
