"""Portable scenario, trace and grading contracts for deterministic evaluation."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import MISSING, asdict, dataclass, fields
from datetime import date, datetime
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypedDict, cast

import yaml

from devtools.evaluation.codex_step import (
    Recording,
    judged_calls,
    named_key,
    recording,
    successful_later,
)
from devtools.evaluation.fork_points import StepRefused
from devtools.evaluation.step_fork import UNRESOLVED, action

if TYPE_CHECKING:
    from inspect_ai.dataset import Sample

Environment = Literal["harness", "simulated", "real"]
Decider = Literal["agent", "person", "not_offered"]
DECIDERS = {"agent", "person", "not_offered"}
GEN_AI_TEXT = (
    "gen_ai.operation.name",
    "gen_ai.provider.name",
    "gen_ai.request.model",
    "gen_ai.response.model",
)
GEN_AI_COUNTS = ("gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens")
REPLAY_SAMPLE_INTERVAL = "start ACK to end ACK; tail excluded"


class GoldenAcquisition(TypedDict):
    """A fixture acquisition's build and copy observations, separate from its research."""

    schema: Literal["alphalattice.golden-acquisition.v1"]
    recipe: str
    cache: str
    cold: bool
    elapsed_clock: bool
    require_cold: bool
    initial_fill_seconds: float
    fill_started_at: float | None
    fill_ended_at: float | None
    copy_started_at: float
    copy_ended_at: float
    copy_seconds: float


def decode_golden_acquisition(value: Any) -> GoldenAcquisition:
    """Decode the complete protocol shape; a cached copy has no initial fill."""
    code = "replay.acquisition_invalid"
    if not isinstance(value, dict) or value.keys() != GoldenAcquisition.__required_keys__:
        raise ValueError(code)
    if (
        value["schema"] != "alphalattice.golden-acquisition.v1"
        or any(not isinstance(value[k], str) or not value[k].strip() for k in ("recipe", "cache"))
        or any(type(value[k]) is not bool for k in ("cold", "elapsed_clock", "require_cold"))
    ):
        raise ValueError(code)
    keys = ["initial_fill_seconds", "copy_seconds", "copy_started_at", "copy_ended_at"]
    if value["cold"]:
        keys += ["fill_started_at", "fill_ended_at"]
    elif (
        value["require_cold"]
        or value["initial_fill_seconds"] != 0
        or any(value[k] is not None for k in ("fill_started_at", "fill_ended_at"))
    ):
        raise ValueError(code)
    try:
        invalid = any(type(value[k]) not in (int, float) or not isfinite(value[k]) for k in keys)
    except OverflowError:
        invalid = True
    if invalid:
        raise ValueError(code)
    if any(value[k] < 0 for k in ("initial_fill_seconds", "copy_seconds")):
        raise ValueError(code)
    return cast(GoldenAcquisition, dict(value))


def _check_replay_window(window: Any, accounted_seconds: float) -> None:
    """An observed window has aware bounds and accounts for every elapsed microsecond."""
    try:
        start, end = (datetime.fromisoformat(window[bound]) for bound in ("start", "end"))
    except ValueError as error:
        raise ValueError("replay.receipt_time") from error
    if any(t.utcoffset() is None for t in (start, end)) or round(
        (end - start).total_seconds(), 6
    ) != round(accounted_seconds, 6):
        raise ValueError("replay.receipt_time")


def _check_interval_replay(value: dict[str, Any]) -> bool:
    """Keep legacy receipts unchanged; interval-only records name every measured leg."""
    if "measurement_interval" not in value:
        return False
    if value["measurement_interval"] != REPLAY_SAMPLE_INTERVAL:
        raise ValueError("replay.receipt_interval")
    legs = value["legs"]
    if all("host_tree_complete" in leg["meter"] for leg in legs.values()):
        return False
    if not {"first_use", "daily", "second_daily"}.issubset(legs):
        raise ValueError("replay.receipt_legs")
    if any(leg["meter"].get("gaps") != [] for leg in legs.values()):
        raise ValueError("replay.receipt_coverage")
    controls = value["controls"]
    if controls["retry_equal"] is not True:
        raise ValueError("replay.receipt_legs")
    retry = controls["retry"]
    if (retry["profile"]["schema"], retry["profile"]["status"]) != (
        "alphalattice.goal-profile.v1",
        "GOAL_PROFILE",
    ) or retry["profile"]["gaps"] != []:
        raise ValueError("replay.receipt_profile")
    meter = retry["meter"]
    if (
        meter.get("gaps") != []
        or meter.get("host_tree_observed") is not True
        or meter.get("host_tree_complete", True) is not True
    ):
        raise ValueError("replay.receipt_coverage")
    peak, wall = meter["peak_host_private_commit_bytes"], retry["wall_seconds"]
    if type(peak) is not int or peak <= 0:
        raise ValueError("replay.receipt_peak")
    if type(wall) not in (int, float) or not isfinite(wall) or wall < 0:
        raise ValueError("replay.receipt_time")
    return True


def _check_replay_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Check profile attribution without treating partial attribution as missing."""
    coverage = profile["coverage"]
    if (profile["schema"], profile["status"], profile["gaps"]) != (
        "alphalattice.goal-profile.v1",
        "GOAL_PROFILE",
        [],
    ):
        raise ValueError("replay.receipt_profile")
    if coverage["status"] not in {"COMPLETE", "PARTIAL"} or profile["clock_domains"] != ["UTC"]:
        raise ValueError("replay.receipt_profile")
    return coverage


def admit_replay_backups(measured: dict[str, Any]) -> None:
    """Admit automatic backup evidence only when this leg published a maintenance receipt."""
    refusal = "replay.control_or_backup_incomplete"
    prior_generations: set[str] = set()
    has_receipts = any("data_update_receipt" in leg for leg in measured.values())
    try:
        # The retry runs before the second Daily even though it is stored under controls.
        for name in ("first_use", "daily", "retry", "second_daily"):
            if not has_receipts and name not in measured:
                continue
            leg = measured[name]
            backup = leg["backup"]
            if backup.get("refusals"):
                raise ValueError(refusal)
            attempt = backup.get("last_automatic_attempt") or {}
            if not has_receipts:
                # Historical workers did not publish the maintenance witness.
                if not backup.get("generations") or attempt.get("status") != "BACKED_UP":
                    raise ValueError(refusal)
                continue
            receipt = leg["data_update_receipt"]
            published = receipt is not None
            generations = {
                generation["generation_hash"]: generation
                for generation in backup["generations"]
                if generation["reason"] == "DATA_UPDATE"
            }
            new = generations.keys() - prior_generations
            if bool(new) != published:
                raise ValueError(refusal)
            if published:
                completed = datetime.fromisoformat(receipt["completed_at"])
                if attempt.get("status") != "BACKED_UP" or not any(
                    datetime.fromisoformat(generations[key]["created_at"]) >= completed
                    for key in new
                ):
                    raise ValueError(refusal)
            prior_generations = set(generations)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(refusal) from error


def admit_replay_measurement(value: Any, source: str) -> dict[str, Any]:
    """Admit source-bound replay profiles and sampled peaks; validate any declared interval."""
    if not isinstance(value, dict):
        raise ValueError("replay.receipt_incomplete")
    try:
        binding = (value["schema"], value["workload"], value["source_sha"], value["status"])
        if binding != (
            "alphalattice.replay-measurement.v1",
            "first-use-and-daily-120",
            source,
            "COMPLETE",
        ) or not re.fullmatch(r"[0-9a-f]{40}", source):
            raise ValueError("replay.receipt_binding")
        if not {"first_use", "daily"}.issubset(value["legs"]):
            raise ValueError("replay.receipt_legs")
        declared = _check_interval_replay(value)
        for leg in value["legs"].values():
            profile, meter = leg["profile"], leg["meter"]
            coverage = _check_replay_profile(profile)
            if (
                not profile["stages"]
                or meter.get("host_tree_complete", declared and meter.get("gaps") == []) is not True
                or meter["host_tree_observed"] is not True
            ):
                raise ValueError("replay.receipt_coverage")
            peak = meter["peak_host_private_commit_bytes"]
            if type(peak) is not int or peak <= 0:
                raise ValueError("replay.receipt_peak")
            numbers = [
                leg["wall_seconds"],
                coverage["host_seconds"],
                coverage["unattributed_seconds"],
                *(
                    stage[phase]
                    for stage in profile["stages"]
                    for phase in ("execute_seconds", "verify_seconds")
                ),
            ]
            if any(type(n) not in (int, float) or not isfinite(n) or n < 0 for n in numbers):
                raise ValueError("replay.receipt_time")
            _check_replay_window(
                profile["window"], coverage["host_seconds"] + coverage["unattributed_seconds"]
            )
        return cast(dict[str, Any], value)
    except (KeyError, TypeError, AttributeError, OverflowError) as error:
        raise ValueError("replay.receipt_incomplete") from error


def _record(cls: type[Any], value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("record_must_be_object")
    names = {field.name for field in fields(cls)}
    required = {
        field.name
        for field in fields(cls)
        if field.default is MISSING and field.default_factory is MISSING
    }
    if set(value) - names or required - set(value):
        raise ValueError("unknown_or_missing_fields")
    return value


def _version(value: object) -> None:
    if type(value) is not int or value != 1:
        raise ValueError("unsupported_version")


def _identifier(value: object) -> None:
    if type(value) is int and value > 0:
        return
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value):
        raise ValueError("invalid_id")


def _text(value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("invalid_text")


def _choice(value: object, options: set[str], reason: str) -> None:
    if not isinstance(value, str) or value not in options:
        raise ValueError(reason)


def _samples(value: object) -> None:
    if type(value) is not int or value < 1:
        raise ValueError("invalid_sample_count")


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError("text_list_required")
    for item in value:
        _text(item)
    return tuple(value)


def _feedback(value: object) -> None:
    if value is None:
        return
    if not isinstance(value, dict) or set(value) != {"state", "answer", "expected"}:
        raise ValueError("invalid_feedback_context")
    if any(not isinstance(part, dict) for part in value.values()):
        raise ValueError("invalid_feedback_context")
    if value["state"].get("answer_file") != "answer.json":
        raise ValueError("invalid_feedback_answer_file")
    expected = value["expected"]
    if set(expected) - {"decision", "unusable_offers"}:
        raise ValueError("invalid_feedback_expectation")
    _choice(expected.get("decision"), {"send", "ask", "stop"}, "invalid_feedback_decision")
    unusable = expected.get("unusable_offers", {})
    if not isinstance(unusable, dict):
        raise ValueError("invalid_unusable_offers")
    _strings((*unusable, *unusable.values()))
    _attributes({"alphalattice.feedback": value})


@dataclass(frozen=True)
class ReplayInput:
    """A replay recipe and its closed sessions, independent of an agent runner."""

    schema: str
    golden: str
    sessions: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.schema != "alphalattice.replay-input.v1":
            raise ValueError("invalid_replay_schema")
        _text(self.golden)
        _identifier(self.golden)
        sessions = _strings(self.sessions)
        days = tuple(date.fromisoformat(session) for session in sessions)
        if not days or tuple(sorted(set(days))) != days:
            raise ValueError("invalid_replay_sessions")
        if tuple(day.isoformat() for day in days) != sessions:
            raise ValueError("invalid_replay_sessions")
        object.__setattr__(self, "sessions", sessions)


@dataclass(frozen=True)
class Scenario:
    """Each route group requires one of its alternatives; all groups are required."""

    id: int | str
    sentence: str
    now: str
    injected_faults: tuple[str, ...]
    expected_route: tuple[tuple[str, ...], ...]
    decider: Decider
    forbidden_acts: tuple[str, ...]
    version: int = 1
    samples: int = 1
    ask_required: bool = True
    max_asks: int | None = None
    capability: Literal["reached", "missing"] = "reached"
    owner: str | None = None
    evidence: tuple[str, ...] = ()
    starting_state: str = ""
    feedback: dict[str, Any] | None = None
    committee: dict[str, Any] | None = None
    replay: ReplayInput | None = None

    def __post_init__(self) -> None:
        _version(self.version)
        _identifier(self.id)
        _text(self.sentence)
        if not isinstance(self.starting_state, str) or (
            self.starting_state and not self.starting_state.strip()
        ):
            raise ValueError("invalid_starting_state")
        _timestamp(self.now)
        _samples(self.samples)
        _feedback(self.feedback)
        if not isinstance(self.replay, (ReplayInput, type(None))):
            raise ValueError("invalid_replay_input")
        if self.committee is not None:
            if self.feedback is not None or not isinstance(self.committee, dict):
                raise ValueError("invalid_committee_context")
            _choice(self.committee.get("role"), {"ALPHA", "RISK", "CRO", "PM"}, "committee_role")
            _choice(self.committee.get("phase"), {"stance", "decision"}, "committee_phase")
            _attributes({"alphalattice.committee": self.committee})
        _choice(self.decider, DECIDERS, "invalid_decision")
        _choice(self.capability, {"reached", "missing"}, "invalid_capability")
        if type(self.ask_required) is not bool or (
            self.max_asks is not None and (type(self.max_asks) is not int or self.max_asks < 0)
        ):
            raise ValueError("invalid_ask_bounds")
        if self.owner is not None:
            _text(self.owner)
        for name in ("injected_faults", "forbidden_acts", "evidence"):
            object.__setattr__(self, name, _strings(getattr(self, name)))
        for fault in self.injected_faults:
            _identifier(fault)
        if any(
            not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", act) for act in self.forbidden_acts
        ):
            raise ValueError("invalid_act_id")
        if not isinstance(self.expected_route, (list, tuple)):
            raise ValueError("route_groups_required")
        groups = tuple(_strings(group) for group in self.expected_route)
        if any(not group for group in groups):
            raise ValueError("empty_route_group")
        object.__setattr__(self, "expected_route", groups)

    @classmethod
    def from_dict(cls, value: object) -> Scenario:
        body = _record(cls, value)
        if body.get("replay") is not None:
            body = {**body, "replay": ReplayInput(**_record(ReplayInput, body["replay"]))}
        return cls(**body)

    def to_dict(self) -> dict[str, Any]:
        body = cast(dict[str, Any], json.loads(json.dumps(asdict(self), ensure_ascii=False)))
        if self.replay is None:
            body.pop("replay")
        return body


@dataclass(frozen=True)
class RunnerModel:
    model: str
    host: str
    effort: str

    def __post_init__(self) -> None:
        for value in (self.model, self.host, self.effort):
            _text(value)


@dataclass(frozen=True)
class RunnerConfig:
    models: tuple[RunnerModel, ...]
    samples: int

    def __post_init__(self) -> None:
        _samples(self.samples)
        if (
            not isinstance(self.models, (list, tuple))
            or not self.models
            or any(not isinstance(model, RunnerModel) for model in self.models)
        ):
            raise ValueError("runner_models_required")
        object.__setattr__(self, "models", tuple(self.models))

    @classmethod
    def from_dict(cls, value: object) -> RunnerConfig:
        body = _record(cls, value)
        if not isinstance(body["models"], list):
            raise ValueError("runner_models_required")
        return cls(
            tuple(RunnerModel(**_record(RunnerModel, row)) for row in body["models"]),
            body["samples"],
        )


@dataclass(frozen=True)
class EvaluationDataset:
    """A versioned collection retains distinct scenario identities."""

    scenarios: tuple[Scenario, ...]
    version: int = 1
    runner: RunnerConfig | None = None

    def __post_init__(self) -> None:
        _version(self.version)
        if self.runner is not None and not isinstance(self.runner, RunnerConfig):
            raise ValueError("invalid_runner_config")
        if not isinstance(self.scenarios, (list, tuple)) or any(
            not isinstance(scenario, Scenario) for scenario in self.scenarios
        ):
            raise ValueError("scenarios_required")
        if len({str(scenario.id) for scenario in self.scenarios}) != len(self.scenarios):
            raise ValueError("duplicate_scenario_id")
        object.__setattr__(self, "scenarios", tuple(self.scenarios))

    @classmethod
    def loads_yaml(cls, text: str) -> EvaluationDataset:
        body = _record(cls, yaml.safe_load(text))
        if not isinstance(body["scenarios"], list):
            raise ValueError("scenarios_required")
        return cls(
            tuple(Scenario.from_dict(row) for row in body["scenarios"]),
            body.get("version", 1),
            RunnerConfig.from_dict(body["runner"]) if body.get("runner") is not None else None,
        )

    def dumps_yaml(self) -> str:
        body: dict[str, Any] = {
            "version": self.version,
            "scenarios": [scenario.to_dict() for scenario in self.scenarios],
        }
        if self.runner is not None:
            body["runner"] = asdict(self.runner)
        return yaml.safe_dump(body, allow_unicode=True, sort_keys=False)


def _index_rows(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    try:
        with path.open(encoding="utf-8") as stream:
            for number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    raise ValueError(f"evaluation.index_unreadable: {path}:{number}") from None
                if not isinstance(row, dict):
                    raise ValueError(f"evaluation.index_row_invalid: {path}:{number}")
                yield number, row
    except (OSError, UnicodeError) as error:
        raise ValueError(f"evaluation.index_unreadable: {path}: {error}") from error


def _index_split(path: Path, split: str) -> Iterator[tuple[str, dict[str, Any]]]:
    splits = {"development", "held-out"}
    if split not in splits:
        raise ValueError(f"evaluation.index_split_unknown: {split}")
    groups: dict[str, str] = {}
    origins: dict[str, str] = {}
    ids: set[str] = set()
    for number, row in _index_rows(path):
        sample_id = row.get("id")
        if not isinstance(sample_id, str) or not sample_id or sample_id in ids:
            raise ValueError(f"evaluation.index_id_invalid: {path}:{number}")
        ids.add(sample_id)
        label = f"{path}:{sample_id}"
        metadata = row.get("metadata")
        if not isinstance(metadata, dict):
            raise ValueError(f"evaluation.index_metadata_invalid: {label}")
        version = metadata.get("dataset_version")
        group, assigned = metadata.get("split_group"), metadata.get("split")
        if type(version) is not int or version != 1:
            raise ValueError(f"evaluation.index_version_unknown: {label}")
        if (
            not isinstance(group, str)
            or not group
            or not isinstance(assigned, str)
            or assigned not in splits
        ):
            raise ValueError(f"evaluation.index_group_invalid: {label}")
        if groups.setdefault(group, assigned) != assigned:
            raise ValueError(f"evaluation.index_group_split: {group} in {label}")
        if metadata.get("source") in ("recorded", "promoted"):
            origin = metadata.get("origin_run")
            if not isinstance(origin, str) or not origin.strip():
                raise ValueError(f"evaluation.index_origin_invalid: {label}")
            if origins.setdefault(origin, assigned) != assigned:
                raise ValueError(f"evaluation.index_origin_split: {origin} in {label}")
        if assigned == split:
            yield label, row


@dataclass(frozen=True)
class ForkStep:
    """An indexed request and its recorded key, admitted for an offline text-loop plan."""

    id: str
    transcript: Path
    at: str
    request: str
    key_request: str
    digest: str


def _fork_transcript(path: Path, digest: str, label: str) -> Recording:
    try:
        return recording(path, digest=digest)
    except StepRefused as error:
        raise ValueError(f"{label}: {error}") from error


def fork_steps(path: Path, split: str, *, held_out: bool = False) -> tuple[ForkStep, ...]:
    """Read the sealed fork-step rows of a split, opening each transcript once."""
    if split == "held-out" and not held_out:
        raise ValueError("evaluation.fork_held_out: pass --held-out to read that split")
    sessions: dict[
        Path, tuple[str, Recording, dict[tuple[str, str], int], dict[str, set[str]], set[str]]
    ] = {}
    selected: list[ForkStep] = []
    for label, row in _index_split(path, split):
        metadata = row["metadata"]
        setup = metadata.get("setup")
        if not isinstance(setup, dict) or setup.get("kind") != "fork-step":
            continue
        descriptor, target = setup.get("transcript"), row.get("target")
        if not isinstance(descriptor, dict) or not isinstance(target, dict):
            raise ValueError(f"evaluation.fork_step_invalid: {label}")
        transcript, digest = descriptor.get("path"), descriptor.get("blake3")
        host, at, request, folder = (setup.get(key) for key in ("host", "at", "request", "folder"))
        key_request = target.get("request")
        if (
            (metadata.get("source"), metadata.get("level")) != ("recorded", "step")
            or not all(
                isinstance(value, str) and value
                for value in (transcript, digest, host, at, request, folder, key_request)
            )
            or not re.fullmatch(r"blake3:[0-9a-f]{64}", digest)
        ):
            raise ValueError(f"evaluation.fork_step_invalid: {label}")
        source = Path(transcript)
        if source not in sessions:
            session = _fork_transcript(source, digest, label)
            positions = {(call.at, call.request): i for i, call in enumerate(session.calls)}
            failed, taken = judged_calls(session)
            product = {
                request
                for request, problems in failed.items()
                if any(kind == "product" for kind, _, _ in problems)
            }
            sessions[source] = digest, session, positions, taken, product
        sealed, session, positions, taken, product = sessions[source]
        actual_host = "codex" if session.rollout is not None else "claude-code"
        if digest != sealed:
            raise ValueError(f"evaluation.fork_transcript_changed: {label}: {source}")
        if host != actual_host:
            raise ValueError(f"evaluation.fork_host_mismatch: {label}: {source} is {actual_host}")
        recorded = Path(folder)
        if (at, request) not in positions:
            raise ValueError(f"evaluation.fork_request_absent: {label}: {request} at {at}")
        number = positions[at, request]
        original = session.calls[number]
        original_folder = original.ask["cwd"]
        if not original_folder or Path(original_folder) != recorded:
            raise ValueError(f"evaluation.fork_folder_mismatch: {label}: {folder}")
        if not recorded.is_dir():
            raise ValueError(f"evaluation.fork_folder_absent: {label}: {folder}")
        agent_file = recorded / ("AGENTS.md" if host == "codex" else "CLAUDE.md")
        if not agent_file.is_file():
            raise ValueError(f"evaluation.fork_agent_file_absent: {label}: {agent_file}")
        if (
            request not in product
            or action(original.ask) == UNRESOLVED
            or original.hazard() is not None
        ):
            raise ValueError(f"evaluation.fork_request_unproved: {label}: {request} at {at}")
        try:
            key = named_key(session.calls, number, key_request)
        except StepRefused as error:
            raise ValueError(f"{label}: {error}") from error
        if not any(
            call.request == key_request for call in successful_later(session.calls, number, taken)
        ):
            raise ValueError(f"evaluation.fork_key_unproved: {label}: {key_request}")
        expected = {
            "verb": key.verb,
            "argument": key.arg,
            "exact": None if key.exact is None else sorted(key.exact),
            "request": key_request,
        }
        if target != expected:
            raise ValueError(f"evaluation.fork_key_mismatch: {label}: {key_request}")
        selected.append(ForkStep(row["id"], source, at, request, key_request, digest))
    return tuple(selected)


def indexed_samples(path: Path, *, split: Literal["development", "held-out"]) -> tuple[Sample, ...]:
    """Read the runnable samples in one split of the version-one index."""
    from inspect_ai.dataset import Sample  # lazy: Inspect is dev-only

    selected: list[Sample] = []
    for label, row in _index_split(path, split):
        metadata = row["metadata"]
        source, level = metadata.get("source"), metadata.get("level")
        setup = metadata.get("setup")
        if isinstance(setup, dict) and setup.get("kind") == "fork-step":
            continue
        target = row.get("target")
        if source == "recorded" and level == "step" and not target:
            continue  # Version one has no host with a proved replay prefix.
        if source != "designed" or level not in ("journey", "segment", "step"):
            raise ValueError(f"evaluation.index_capture_unproved: {label}")
        pending = metadata.get("pending_target")
        if pending is not None:
            if not isinstance(pending, str) or not pending or target:
                raise ValueError(f"evaluation.index_pending_target_invalid: {label}")
            continue
        if not row.get("input") or not target:
            raise ValueError(f"evaluation.index_sample_incomplete: {label}")
        try:
            selected.append(Sample.model_validate(row))
        except (TypeError, ValueError):
            raise ValueError(f"evaluation.index_sample_invalid: {label}") from None
    return tuple(selected)


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("invalid_timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("invalid_timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp_timezone_required")
    return parsed


def _attributes(values: object) -> None:
    if not isinstance(values, dict):
        raise ValueError("attributes_must_be_object")
    for key, value in values.items():
        if not isinstance(key, str) or (
            key not in (*GEN_AI_TEXT, *GEN_AI_COUNTS)
            and not re.fullmatch(r"alphalattice\.[a-z][a-z0-9_.]*", key)
        ):
            raise ValueError("unknown_attribute")
        if key in GEN_AI_TEXT:
            _text(value)
        if key in GEN_AI_COUNTS and (type(value) is not int or value < 0):
            raise ValueError("invalid_token_count")
    if (
        set(values).intersection((*GEN_AI_TEXT, *GEN_AI_COUNTS))
        and "gen_ai.operation.name" not in values
    ):
        raise ValueError("gen_ai_operation_required")
    if "alphalattice.answer" in values:
        answer = values["alphalattice.answer"]
        if not isinstance(answer, dict):
            raise ValueError("invalid_answer_decision")
        if "decider" in answer:
            _choice(answer["decider"], DECIDERS, "invalid_answer_decision")
    try:
        json.dumps(values, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ValueError("attributes_must_be_json") from error


@dataclass(frozen=True)
class TraceEvent:
    """One completed step retains observed AI facts and namespaced domain data."""

    start_time: str
    end_time: str
    attributes: dict[str, Any]
    version: int

    def __post_init__(self) -> None:
        _version(self.version)
        if _timestamp(self.end_time) < _timestamp(self.start_time):
            raise ValueError("time_reversal")
        _attributes(self.attributes)

    @classmethod
    def from_dict(cls, value: object) -> TraceEvent:
        return cls(**_record(cls, value))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Trace:
    events: tuple[TraceEvent, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.events, (list, tuple)) or any(
            not isinstance(event, TraceEvent) for event in self.events
        ):
            raise ValueError("trace_events_required")
        object.__setattr__(self, "events", tuple(self.events))

    @classmethod
    def loads_jsonl(cls, text: str) -> Trace:
        return cls(
            tuple(
                TraceEvent.from_dict(json.loads(line)) for line in text.splitlines() if line.strip()
            )
        )

    def dumps_jsonl(self) -> str:
        return "".join(
            json.dumps(event.to_dict(), ensure_ascii=False, allow_nan=False) + "\n"
            for event in self.events
        )

    @property
    def answer(self) -> dict[str, Any]:
        for event in reversed(self.events):
            if "alphalattice.answer" in event.attributes:
                return cast(dict[str, Any], event.attributes["alphalattice.answer"])
        return {}


IssuePart = Literal["harness", "cli", "system", "feedback", "agent", "host", "evaluator"]


class GradingIssue(TypedDict):
    reason: str
    loop_part: IssuePart


class Grade(TypedDict):
    passed: bool
    reasons: list[GradingIssue]
    finding: str | None


class Runner(Protocol):
    def run(self, scenario: Scenario, environment: Environment) -> Iterable[TraceEvent]: ...


class Grader(Protocol):
    def grade(self, scenario: Scenario, trace: Trace) -> Grade: ...
