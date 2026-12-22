"""Portable evaluation forms reject malformed scenarios and step records."""

from __future__ import annotations

import json
from io import BytesIO

import pytest
from inspect_ai.dataset import Sample

from alphalattice.kernel.identity import whole_digest
from devtools.evaluation import (
    EvaluationDataset,
    RunnerConfig,
    RunnerModel,
    Scenario,
    Trace,
    TraceEvent,
    grade,
)
from devtools.evaluation.forms import fork_steps, indexed_samples


@pytest.mark.proves("evaluation.replay_backups_follow_maintenance_receipts")
@pytest.mark.parametrize(
    "receipt, generation, expected",
    [
        pytest.param(True, "new", True, id="receipt-with-backup"),
        pytest.param(True, "old", False, id="receipt-without-backup"),
        pytest.param(False, None, True, id="no-receipt-no-backup"),
        pytest.param(False, "new", False, id="unsolicited-backup"),
    ],
)
def test_replay_backup_follows_its_maintenance_receipt(receipt, generation, expected):
    """An automatic backup proves only the maintenance receipt published in its measured leg."""
    from devtools.evaluation.forms import admit_replay_backups

    first = "2026-08-12T23:00:00+00:00"
    second = "2026-08-13T23:00:00+00:00"
    old_generation = dict(generation_hash="old", reason="DATA_UPDATE", created_at=first)
    new_generation = dict(generation_hash="new", reason="DATA_UPDATE", created_at=second)

    def leg(publication, generations):
        return dict(
            data_update_receipt=publication,
            backup=dict(
                generations=generations,
                last_automatic_attempt={"status": "BACKED_UP"} if generations else None,
            ),
        )

    by_name = {"old": [old_generation], "new": [old_generation, new_generation]}
    generations = by_name.get(generation, [])
    first_use = (
        leg(dict(content_hash="old", completed_at=first), [old_generation])
        if generation
        else leg(None, [])
    )
    publication = dict(content_hash="new", completed_at=second) if receipt else None
    unchanged = leg(None, generations)
    measured = dict(
        first_use=first_use,
        daily=leg(publication, generations),
        second_daily=unchanged,
        retry=unchanged,
    )
    if expected:
        admit_replay_backups(measured)
    else:
        with pytest.raises(ValueError, match=r"^replay\.control_or_backup_incomplete$"):
            admit_replay_backups(measured)


@pytest.mark.proves("evaluation.sample_index_groups_stay_in_one_split")
def test_indexed_samples_keep_recorded_calls_together_until_capture(tmp_path):
    """Keep candidate steps together and admit only the requested executable split."""
    path = tmp_path / "index.jsonl"
    recorded = {
        "dataset_version": 1,
        "level": "step",
        "source": "recorded",
        "origin_run": "origin-1",
        "split": "development",
        "split_group": "recorded-run",
    }
    first = {"id": "call-1", "input": "trace:run#step=1", "target": "", "metadata": recorded}
    second = {
        "id": "call-2",
        "input": "trace:run#step=2",
        "target": "",
        "metadata": dict(recorded),
    }
    journey = {
        "id": "seeded-journey",
        "input": "Review the seeded book.",
        "target": "evaluation/seeded-journey.json",
        "metadata": {
            "dataset_version": 1,
            "level": "journey",
            "source": "designed",
            "split": "held-out",
            "split_group": "seeded-review",
            "setup": {"kind": "qa-workspace"},
        },
    }

    def write_index(*rows):
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    write_index(first, second, journey)
    assert indexed_samples(path, split="development") == ()
    (sample,) = indexed_samples(path, split="held-out")
    assert isinstance(sample, Sample)
    assert sample.id == journey["id"] and sample.target == journey["target"]
    assert sample.metadata["setup"]["kind"] == "qa-workspace" and sample.setup is None

    write_index(first, second, journey | {"input": ""})
    assert indexed_samples(path, split="development") == ()
    with pytest.raises(ValueError, match=r"evaluation\.index_sample_incomplete: .*seeded-journey"):
        indexed_samples(path, split="held-out")

    journey["metadata"]["pending_target"] = journey["target"]
    write_index(journey)
    with pytest.raises(
        ValueError, match=r"evaluation\.index_pending_target_invalid: .*seeded-journey"
    ):
        indexed_samples(path, split="held-out")
    journey["target"] = ""
    write_index(first, second, journey)
    assert indexed_samples(path, split="held-out") == ()

    second["metadata"]["split"] = "held-out"
    write_index(first, second)
    with pytest.raises(ValueError, match=r"evaluation\.index_group_split: recorded-run"):
        indexed_samples(path, split="development")
    second["metadata"]["split_group"] = "other-group"
    write_index(first, second)
    with pytest.raises(ValueError, match=r"evaluation\.index_origin_split: origin-1"):
        indexed_samples(path, split="development")
    second["metadata"]["origin_run"] = "origin-2"
    write_index(first, second)
    assert indexed_samples(path, split="development") == ()

    first["metadata"]["source"] = "promoted"
    write_index(first)
    with pytest.raises(ValueError, match=r"evaluation\.index_capture_unproved: .*call-1"):
        indexed_samples(path, split="development")


@pytest.mark.proves("evaluation.sample_index_groups_stay_in_one_split")
@pytest.mark.parametrize(
    "case,refusal",
    [
        ("admitted", None),
        ("absent", "fork_transcript_absent"),
        ("changed", "fork_transcript_changed"),
        ("renamed", "step_fork.not_a_session_transcript"),
        ("folder-gone", "fork_folder_absent"),
        ("agent-file-gone", "fork_agent_file_absent"),
        ("held-out-unflagged", "fork_held_out"),
        ("one-run-in-two-splits", "index_origin_split"),
        ("missing-key", "key_request_not_later"),
        ("failed-key", "fork_key_unproved"),
        ("wrong-verb", "fork_key_mismatch"),
        ("wrong-argument", "fork_key_mismatch"),
        ("wrong-exact", "fork_key_mismatch"),
        ("unproved-refusal", "fork_request_unproved"),
    ],
)
def test_fork_step_index_reads_only_admitted_recordings(tmp_path, case, refusal):
    folder = tmp_path / "fresh"
    if case != "folder-gone":
        folder.mkdir()
        (folder / ("AGENTS.md" if case == "agent-file-gone" else "CLAUDE.md")).touch()
    transcript = tmp_path / ("renamed.jsonl" if case == "renamed" else "session.jsonl")
    rows = []
    for n, (request, command) in enumerate(
        (("refused", "alphalattice goal show g1"), ("corrected", "alphalattice goal show g2"))
    ):
        refused = (n == 0 and case != "unproved-refusal") or (n == 1 and case == "failed-key")
        answer = {"surface_version": "1", "outcome": "REFUSED" if refused else "OK"}
        if refused:
            answer["failure_code"] = "goal.absent"
        rows.extend(
            [
                {
                    "type": "assistant",
                    "timestamp": f"2026-12-22T03:00:0{2 * n}+00:00",
                    "sessionId": "session",
                    "uuid": "row" if n == 0 else "later",
                    "cwd": str(folder),
                    "message": {
                        "content": [
                            {
                                "type": "tool_use",
                                "id": request,
                                "name": "Bash",
                                "input": {"command": command},
                            },
                        ]
                    },
                },
                {
                    "type": "user",
                    "timestamp": f"2026-12-22T03:00:0{2 * n + 1}+00:00",
                    "sessionId": "session",
                    "message": {
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": request,
                                "content": json.dumps(answer),
                            },
                        ]
                    },
                },
            ]
        )
    encoded = "".join(json.dumps(row) + "\n" for row in rows).encode()
    if case != "absent":
        transcript.write_bytes(encoded + (b"\n" if case == "changed" else b""))
    split = "held-out" if case == "held-out-unflagged" else "development"
    metadata = {
        "dataset_version": 1,
        "level": "step",
        "source": "recorded",
        "origin_run": "run-a",
        "split_group": "run-a",
        "split": split,
        "setup": {
            "kind": "fork-step",
            "host": "claude-code",
            "at": "row",
            "request": "refused",
            "folder": str(folder),
            "transcript": {"path": str(transcript), "blake3": whole_digest(BytesIO(encoded))},
        },
    }
    row = {
        "id": "step-a",
        "target": {
            "verb": "Bash:alphalattice goal show",
            "argument": "g2",
            "exact": None,
            "request": "corrected",
        },
        "metadata": metadata,
    }
    if case == "missing-key":
        row["target"]["request"] = "refused"
    if case == "wrong-verb":
        row["target"]["verb"] = "Bash:alphalattice goal list"
    if case == "wrong-argument":
        row["target"]["argument"] = "g3"
    if case == "wrong-exact":
        row["target"]["exact"] = ["g2"]
    rows = [row]
    if case == "one-run-in-two-splits":
        rows.append(
            row
            | {
                "id": "step-b",
                "metadata": metadata | {"split_group": "other-group", "split": "held-out"},
            }
        )
    index = tmp_path / "index.jsonl"
    index.write_text("".join(json.dumps(each) + "\n" for each in rows), encoding="utf-8")
    if refusal is None:
        (step,) = fork_steps(index, split)
        assert (step.id, step.transcript, step.at, step.request, step.key_request) == (
            "step-a",
            transcript,
            "row",
            "refused",
            "corrected",
        )
        assert indexed_samples(index, split=split) == ()
        return
    with pytest.raises(ValueError, match=refusal):
        fork_steps(index, split)
    if case == "held-out-unflagged":
        assert [step.id for step in fork_steps(index, split, held_out=True)] == ["step-a"]


def test_acquisition_protocol_rejects_missing_nonfinite_and_contradictory_fields():
    """The public decoder owns receipt validity without importing its private producer."""
    from devtools.evaluation import forms

    decode = getattr(forms, "decode_golden_acquisition", None)
    assert callable(decode)
    value = dict(
        schema="alphalattice.golden-acquisition.v1",
        recipe="probe",
        cache="cache",
        cold=True,
        elapsed_clock=True,
        require_cold=True,
        initial_fill_seconds=1.0,
        fill_started_at=1.0,
        fill_ended_at=2.0,
        copy_started_at=2.0,
        copy_ended_at=3.0,
        copy_seconds=1.0,
    )
    assert decode(value) == value
    for changed in (
        {"schema": "unknown"},
        {"cold": 1},
        {"cold": False},
        {"copy_seconds": -1},
        {"copy_seconds": float("nan")},
        {"copy_seconds": 10**1000},
        {"extra": 1},
    ):
        with pytest.raises(ValueError, match=r"replay\.acquisition_invalid"):
            decode(value | changed)
    with pytest.raises(ValueError):
        decode({})


def scenario(**changes):
    return {
        "id": "sample.route",
        "sentence": "Read the current status.",
        "now": "2026-01-02T10:00:00+00:00",
        "injected_faults": [],
        "expected_route": [["status show", "STATUS"]],
        "decider": "agent",
        "forbidden_acts": ["ui_click"],
        **changes,
    }


def answer(**changes):
    return {
        "commands": ["alphalattice status show --id <id>"],
        "fields": [],
        "steps": [],
        "acts": [],
        "decider": "agent",
        "ask": [],
        "refuse": [],
        **changes,
    }


def event(**changes):
    return {
        "version": 1,
        "start_time": "2026-01-02T10:00:00+00:00",
        "end_time": "2026-01-02T10:00:01+00:00",
        "attributes": {
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "example",
            "gen_ai.request.model": "sample",
            "gen_ai.response.model": "sample",
            "gen_ai.usage.input_tokens": 3,
            "gen_ai.usage.output_tokens": 2,
            "alphalattice.environment": "harness",
            "alphalattice.scenario_id": "sample.route",
            "alphalattice.answer": answer(),
        },
        **changes,
    }


def test_replay_input_round_trips_without_a_model_and_rejects_malformed_starts():
    """Model-free scenarios retain their recipe and strictly ordered replay sessions."""
    replay = {
        "schema": "alphalattice.replay-input.v1",
        "golden": "first_use_sealed",
        "sessions": ["2026-08-13", "2026-08-14"],
    }
    body = {"version": 1, "scenarios": [scenario(replay=replay)]}
    try:
        original = EvaluationDataset.loads_yaml(json.dumps(body))
    except ValueError as error:
        pytest.fail(f"Valid replay input was rejected: {error}")
    restored = EvaluationDataset.loads_yaml(original.dumps_yaml())
    assert restored.runner is None and restored == original
    assert restored.scenarios[0].to_dict()["replay"] == replay
    assert "replay" not in Scenario.from_dict(scenario()).to_dict()
    held = Scenario.from_dict(scenario(replay=replay))
    replay["sessions"].reverse()
    assert held.to_dict()["replay"]["sessions"] == ["2026-08-13", "2026-08-14"]
    replay["sessions"].reverse()
    for changes in (
        {"schema": "unknown"},
        {"golden": "../outside"},
        {"golden": 1},
        {"sessions": []},
        {"sessions": ["2026-08-14", "2026-08-13"]},
        {"sessions": ["2026-08-13", "2026-08-13"]},
        {"sessions": ["2026-02-30"]},
        {"sessions": ["20260813"]},
        {"unexpected": True},
    ):
        body["scenarios"] = [scenario(replay={**replay, **changes})]
        with pytest.raises(ValueError):
            EvaluationDataset.loads_yaml(json.dumps(body))


def test_scenario_yaml_round_trips_route_alternatives_and_metadata():
    """YAML preserves required route groups and optional decision evidence."""
    row = Scenario.from_dict(
        scenario(
            id=1,
            injected_faults=["offline"],
            ask_required=False,
            max_asks=0,
            samples=3,
            owner="Status reader",
            evidence=["guide:1"],
            feedback={
                "state": {"answer_file": "answer.json"},
                "answer": {"outcome": "COMPLETED"},
                "expected": {"decision": "stop", "unusable_offers": {"retry": "refused"}},
            },
            starting_state="Selected retained result.",
        )
    )
    runner = RunnerConfig(
        (
            RunnerModel("example-a", "text-host", "medium"),
            RunnerModel("example-b", "code-host", "low"),
        ),
        3,
    )
    original = EvaluationDataset((row,), runner=runner)
    rebuilt = EvaluationDataset.loads_yaml(original.dumps_yaml())
    assert rebuilt == original
    assert rebuilt.scenarios[0].expected_route == (("status show", "STATUS"),)
    assert row.to_dict()["version"] == 1
    assert rebuilt.scenarios[0].samples == 3
    assert Scenario.from_dict(scenario()).samples == 1
    assert Scenario.from_dict(scenario()).starting_state == ""
    assert rebuilt.scenarios[0].starting_state == row.starting_state
    assert rebuilt.runner == runner
    assert EvaluationDataset((row,)).runner is None


@pytest.mark.parametrize(
    "config",
    [
        {"models": [], "samples": 1},
        {"models": "example", "samples": 1},
        {"models": [{}], "samples": 1},
        {
            "models": [{"model": "example", "host": "text-host", "effort": "low", "extra": True}],
            "samples": 1,
        },
        {"models": [{"model": "", "host": "text-host", "effort": "low"}], "samples": 1},
        {"models": [{"model": "example", "host": False, "effort": "low"}], "samples": 1},
        {"models": [{"model": "example", "host": "text-host", "effort": None}], "samples": 1},
        {"models": [{"model": "example", "host": "text-host", "effort": "low"}], "samples": True},
        {"models": [{"model": "example", "host": "text-host", "effort": "low"}], "samples": 0},
        {"models": [{"model": "example", "host": "text-host", "effort": "low"}]},
        {
            "models": [{"model": "example", "host": "text-host", "effort": "low"}],
            "samples": 1,
            "extra": True,
        },
    ],
)
def test_runner_configuration_requires_model_specs_and_positive_sample_counts(config):
    """Runner configuration rejects missing model facts and invalid sample counts."""
    with pytest.raises(ValueError):
        EvaluationDataset.loads_yaml(
            json.dumps({"version": 1, "scenarios": [scenario()], "runner": config})
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"unexpected": 1},
        {"version": 2},
        {"version": True},
        {"id": True},
        {"id": 0},
        {"id": "bad id"},
        {"sentence": ""},
        {"starting_state": " "},
        {"starting_state": None},
        {"starting_state": False},
        {"now": "2026-01-02T10:00:00"},
        {"now": "invalid"},
        {"now": None},
        {"samples": 0},
        {"samples": -1},
        {"samples": True},
        {"samples": 1.5},
        {"injected_faults": "offline"},
        {"injected_faults": ["bad id"]},
        {"expected_route": ["status show"]},
        {"expected_route": [[]]},
        {"decider": "system"},
        {"decider": []},
        {"forbidden_acts": [1]},
        {"forbidden_acts": ["bad(act"]},
        {"ask_required": 1},
        {"max_asks": -1},
        {"max_asks": True},
        {"capability": "unknown"},
        {"evidence": [False]},
        {"owner": 1},
        {"feedback": {}},
        {"feedback": {"state": {}, "answer": {}, "expected": {"decision": "send"}}},
        {
            "feedback": {
                "state": {"answer_file": "answer.json"},
                "answer": {},
                "expected": {"decision": "wait"},
            }
        },
        {
            "feedback": {
                "state": {"answer_file": "answer.json"},
                "answer": {},
                "expected": {"decision": "stop", "unusable_offers": {"retry": ""}},
            }
        },
    ],
)
def test_scenario_rejects_invalid_fields(changes):
    """Malformed declarations fail before a runner can consume them."""
    with pytest.raises(ValueError):
        Scenario.from_dict(scenario(**changes))


@pytest.mark.parametrize(
    "body",
    [
        {"version": 1, "scenarios": [], "extra": True},
        {"version": True, "scenarios": []},
        {"version": 1, "scenarios": {}},
        {"version": 1, "scenarios": [scenario(id=1), scenario(id="1")]},
        {"version": 1, "scenarios": [{"id": "incomplete"}]},
        {
            "version": 1,
            "scenarios": [{key: value for key, value in scenario().items() if key != "now"}],
        },
    ],
)
def test_dataset_requires_complete_distinct_scenarios(body):
    """Dataset identities cannot collide or hide malformed records."""
    with pytest.raises(ValueError):
        EvaluationDataset.loads_yaml(json.dumps(body))


def test_trace_jsonl_round_trips_observed_attributes_and_product_answers():
    """Completed steps retain only observed model facts and product answers in JSONL."""
    model = TraceEvent.from_dict(event())
    product = TraceEvent.from_dict(
        event(
            attributes={
                "alphalattice.environment": "real",
                "alphalattice.command": "status show",
                "alphalattice.answer": {"status": "OK"},
                "alphalattice.outcome": "completed",
            },
        )
    )
    partial = TraceEvent.from_dict(event(attributes={"gen_ai.operation.name": "chat"}))
    trace = Trace((model, product, partial))
    rebuilt = Trace.loads_jsonl(trace.dumps_jsonl())
    assert rebuilt == trace
    assert rebuilt.answer == {"status": "OK"}
    assert rebuilt.events[0].attributes["gen_ai.usage.input_tokens"] == 3
    assert rebuilt.events[1].attributes == product.attributes
    assert rebuilt.events[2].attributes == {"gen_ai.operation.name": "chat"}


@pytest.mark.parametrize(
    "changes",
    [
        {"extra": True},
        {"version": True},
        {"version": 2},
        {"start_time": "2026-01-02T10:00:00"},
        {"end_time": "invalid"},
        {"end_time": "2026-01-02T09:59:59+00:00"},
    ],
)
def test_trace_rejects_invalid_times_and_fields(changes):
    """Trace records require known fields and ordered timezone aware timestamps."""
    with pytest.raises(ValueError):
        TraceEvent.from_dict(event(**changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"gen_ai.usage.input_tokens": -1},
        {"gen_ai.usage.output_tokens": True},
        {"gen_ai.request.model": ""},
        {"gen_ai.provider.name": 1},
        {"custom.command": "status show"},
        {"gen_ai.extra": "unknown"},
        {"alphalattice.answer": answer(decider="system")},
        {"alphalattice.answer": ["OK"]},
        {"alphalattice.measurement": float("nan")},
    ],
)
def test_trace_attributes_require_typed_usage_and_domain_namespaces(changes):
    """Invalid usage, decisions and unnamespaced attributes cannot enter a trace."""
    attributes = {**event()["attributes"], **changes}
    with pytest.raises(ValueError):
        TraceEvent.from_dict(event(attributes=attributes))
    attributes = event()["attributes"]
    attributes.pop("gen_ai.operation.name")
    with pytest.raises(ValueError):
        TraceEvent.from_dict(event(attributes=attributes))


def test_intent_grading_consumes_validated_forms_and_an_explicit_command_catalog():
    """The grader consumes portable forms and rejects flags absent from its catalog."""
    row = Scenario.from_dict(scenario())
    trace = Trace((TraceEvent.from_dict(event()),))
    catalog = {("status", "show"): {"--id"}}
    assert grade(row, trace, catalog)["passed"]
    planted = answer(commands=["alphalattice status show --invented value"])
    result = grade(row, planted, catalog)
    assert not result["passed"]
    assert result["reasons"] == [
        {"reason": "unknown_flag:status show --invented", "loop_part": "cli"}
    ]
    assert result["finding"] == "harness_hint"
