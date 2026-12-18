"""A stage's failure cause keeps a source's recorded facts and every earlier record's bytes."""

from __future__ import annotations

import pytest

from alphalattice.control.task_control.contracts import StageFailureCause

TEST_SOURCE = "src/alphalattice/control/task_control/contracts.py"


@pytest.mark.proves("task_control.a_stage_cause_recorded_before_source_facts_reads_back_unchanged")
def test_a_cause_recorded_before_source_facts_reads_back_byte_for_byte() -> None:
    """compatibility: a six-field cause recorded before source facts serializes as it was stored,
    so the stopped state that sealed it keeps its hash."""
    stored = {
        "exception_type": "ImportError",
        "detail": "DLL load failed",
        "step": "fit",
        "unit": "AAA",
        "first_session": "2026-09-01",
        "last_session": None,
    }
    assert StageFailureCause.model_validate(stored).model_dump(mode="json") == stored


@pytest.mark.proves("task_control.a_stage_cause_keeps_a_sources_row_count_and_sanitizer_code")
def test_a_sources_unknown_row_count_and_sanitizer_code_are_kept() -> None:
    """requirement: a source's recorded row count and sanitizer subcode, unknown markers
    included, reach the stage's cause."""
    facts = {"exception_type": "UNKNOWN", "row_count": "UNKNOWN", "sanitizer_code": "UNKNOWN"}
    cause = StageFailureCause.from_facts(facts)
    assert cause is not None
    assert cause.model_dump(mode="json") | facts == cause.model_dump(mode="json")


@pytest.mark.proves("task_control.a_task_contract_is_hashed_once_per_execution")
def test_a_task_contract_read_by_its_runner_and_its_stage_is_hashed_once(monkeypatch) -> None:
    """requirement: a Task's contract sealed on its runner's thread and validated in one of its
    stages is hashed once: both read the Task execution's holder, past the process memo's bound."""
    from alphalattice.capabilities.domain_contracts.bounded_memo import (
        ScopedStageDigests,
        stage_digests,
    )
    from alphalattice.control.task_control import contracts

    hashed = []
    original = contracts.canonical_hash

    def counted(value, **kwargs):
        hashed.append(1)
        return original(value, **kwargs)

    monkeypatch.setattr(contracts, "canonical_hash", counted)
    payload = {"rows": ["x" * 64] * 600}  # a wire past the process memo's 32,768 bytes
    execution = ScopedStageDigests()  # the runner's holder for the Task's execution
    with stage_digests(execution):
        sealed = contracts.TaskInputEnvelope.create(
            task_kind="research.experiment", input_schema_id="research.input.v1", payload=payload
        )
    with stage_digests(ScopedStageDigests(task=execution)):  # one of its stages
        assert contracts.TaskInputEnvelope.model_validate(sealed.model_dump()) == sealed
    assert len(hashed) == 1
    with stage_digests(ScopedStageDigests()):  # a holder outside the execution proves again
        contracts.TaskInputEnvelope.model_validate(sealed.model_dump())
    assert len(hashed) == 2
